"""D-263: a no-target move whose user's HP rose writes a heal record (singles and doubles)."""
from types import SimpleNamespace

import pytest

from pipeline.battle.hits import HitTracker
from pipeline.battle.hits_doubles import FieldHitTracker
from tests.test_hits import MOVES, mon, snap
from tests.test_hits_doubles import field

SELF = SimpleNamespace(target=16, secondary=[])
ROWS = {**MOVES, "Roost": SELF, "Recover": SELF, "Rest": SELF}


def run(pages):
    t = HitTracker(lambda: None, None, is_item=lambda n: False, move_row=ROWS.get)
    for text, s in pages:
        t.feed(text, s)
    return t.take_hits()


def heals(hits):
    return [h for h in hits if h.get("heal")]


def test_foe_roost_heals():
    big = lambda hp: {"you": mon("HOTWINGS", 18), "foe": mon("WURMPLE", hp, 2, max_hp=60)}      # noqa: E731
    (h,) = run([("Wild WURMPLE used Roost!", big(20)), ("Wild WURMPLE regained health!", big(50))])
    assert (h["source"], h["move"], h["attacker"], h["target"], h["side"]) == (
        "move", "Roost", "Wild WURMPLE", "WURMPLE", "foe")
    assert h["heal"] is True and h["damage"] == -30 and (h["hp_before"], h["hp_after"]) == (20, 50)
    assert "regained health" in h["text"]


def test_roost_at_full_hp_writes_nothing():
    s = snap(foe_hp=20)
    assert heals(run([("Wild WURMPLE used Roost!", s), ("Wild WURMPLE's HP is full!", s)])) == []
    assert heals(run([("Wild WURMPLE used Roost!", s), ("Wild WURMPLE regained health!", s)])) == []


def test_switch_on_the_seat_writes_nothing():
    other = {"you": mon("HOTWINGS", 18, 1), "foe": mon("ZUBAT", 20, 9, max_hp=60)}
    hits = run([("Wild WURMPLE used Roost!", snap(foe_hp=5)), ("Wild WURMPLE regained health!", other)])
    assert heals(hits) == []


def test_rest_heals():
    hits = run([("Wild WURMPLE used Rest!", snap(foe_hp=5)), ("Wild WURMPLE slept and became healthy!", snap(foe_hp=20))])
    (h,) = heals(hits)
    assert h["move"] == "Rest" and h["damage"] == -15 and "slept and became healthy" in h["text"]


def test_our_side_heals():
    hits = run([("HOTWINGS used Recover!", snap(you_hp=6)), ("HOTWINGS regained health!", snap(you_hp=16))])
    (h,) = heals(hits)
    assert (h["side"], h["attacker"], h["target"], h["damage"], h["hp_before"], h["hp_after"]) == (
        "you", "HOTWINGS", "HOTWINGS", -10, 6, 16)


def test_next_hit_starts_at_heal_hp_after():
    hits = run([("Wild WURMPLE used Roost!", snap(foe_hp=5)), ("Wild WURMPLE regained health!", snap(foe_hp=20)),
                ("HOTWINGS used EMBER!", snap(foe_hp=20)), ("It's super effective!", snap(foe_hp=8))])
    heal, hit = heals(hits)[0], [h for h in hits if h["move"] == "EMBER"][0]
    assert heal["hp_after"] == 20 and hit["hp_before"] == heal["hp_after"] and hit["damage"] == 12


def drun(pages):
    t = FieldHitTracker(lambda: None, lambda m: "EFFECT_HIT", move_row=ROWS.get)
    for text, s in pages:
        t.feed(text, s)
    return t.take_hits()


def test_doubles_roost_attacker_pos_is_target_pos():
    names = ("GALE", "KNOT", "WURMPLE", "ZUBAT")
    hits = drun([("The opposing WURMPLE used Roost!", field(fl=8, names=names)),
                 ("The opposing WURMPLE regained health!", field(fl=18, names=names))])
    (h,) = heals(hits)
    assert h["attacker_pos"] == h["target_pos"] == "foe_left" and h["heal"] is True
    assert (h["move"], h["target"], h["damage"], h["hp_before"], h["hp_after"]) == ("Roost", "WURMPLE", -10, 8, 18)


def test_doubles_other_records_unchanged():
    names = ("GALE", "KNOT", "WURMPLE", "ZUBAT")
    hits = drun([("GALE used Tackle!", field(names=names)),
                 ("The opposing WURMPLE used Roost!", field(fl=12, fr=20, names=names)),
                 ("The opposing WURMPLE regained health!", field(fl=20, fr=20, names=names))])
    tackle = [h for h in hits if h["move"] == "Tackle"]
    assert len(tackle) == 1 and tackle[0]["target_pos"] == "foe_left" and tackle[0]["damage"] == 8 and not tackle[0].get("heal")
    (h,) = heals(hits)
    assert h["attacker_pos"] == h["target_pos"] == "foe_left" and h["damage"] == -8
    assert len(hits) == 2
