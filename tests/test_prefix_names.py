"""Our nicknames that read like the text's foe prefix ("The Wild", "Wild Crab"): never credited to the foe."""
import pytest

from pipeline.battle.conditions import ConditionsTracker, prefix_side
from pipeline.battle.hits import HitTracker
from pipeline.battle.hits_doubles import FieldHitTracker
from tests.test_hits import snap
from tests.test_hits_doubles import field


@pytest.mark.parametrize("nick", ["The Wild", "Wild", "Wild Crab", "The Foe"])
def test_our_nickname_that_reads_like_a_foe_prefix_is_ours(nick):
    s, down = snap(you=nick), snap(you=nick, you_hp=0)
    t = HitTracker()
    ev = t.feed(f"{nick} used TACKLE!", s) + t.feed("The wild WURMPLE used PECK!", s) + t.feed(f"{nick} fainted!", down)
    assert [(h["side"], h["move"]) for h in t.take_hits()] == [("you", "TACKLE"), ("foe", "PECK")]
    assert [(e["type"], e["personality"], e["hit"]["move"]) for e in ev] == [("faint", 1, "PECK")]
    names = (nick, "KNOT", "LOTAD", "ZUBAT")
    t = FieldHitTracker()
    ev = t.feed("The opposing LOTAD used PECK!", field(names=names)) + t.feed(f"{nick} fainted!", field(left=0, names=names))
    assert [(e["type"], e["pos"]) for e in ev] == [("faint", "left")]
    c = ConditionsTracker()
    c.set_names(you=nick, foe="WURMPLE")
    c.feed(f"{nick} used Rollout!")
    c.feed("The wild WURMPLE used Peck!")
    assert c.last_move == {"you": "rollout", "foe": "peck"}
    assert set(c.by_name) == {("you", nick.lower()), ("foe", "wurmple")}
    c.feed(f"{nick} fainted!")
    assert c.last_move == {"you": None, "foe": "peck"}


def test_a_name_that_fits_both_sides_is_unknown():
    assert prefix_side("Wild Crab", {"wild crab"}, {"crab"}) == "unknown"
    assert prefix_side("The wild ZUBAT", {"the wild"}, {"wurmple"}) == "foe"      # a foe not read yet
    assert prefix_side("Wild Crab", {"hotwings"}, {"crab"}) == prefix_side("Wild Crab", {"crab"}, {"crab"}) == "foe"
