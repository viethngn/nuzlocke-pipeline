"""Rollout's streak is known unless there is a reason (note 373): per-battler chains in doubles, the reason in the row."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.actor import BattleActor
from pipeline.battle.conditions import Conditions, ConditionsTracker, Entry, conditions_from_state
from pipeline.battle.matchup import boss_matchup
from pipeline.battle.preview import battle_preview
from pipeline.battle.seats import MOVE_TARGET
from pipeline.rom.tables import Move
from tests.helpers.fake_battle import FakeBattle, make_profile
from tests.test_actor import tables as actor_tables
from tests.test_conditions_actor import seed_turn
from tests.test_matchup import R9, Tables as MatchupTables, foe, member
from tests.test_preview import T, FakeCalc, bmon, state
from tests.test_preview_doubles import MOVES, field_state, mon, preview

ROCK, FLYING = 6, 3
MOVES.setdefault(110, Move(110, "Rollout", ROCK, 0, 30, 90, 20, effect_name="EFFECT_ROLLOUT",
                           target=MOVE_TARGET["selected"]))
MOVES.setdefault(113, Move(113, "Wing Attack", FLYING, 0, 60, 100, 35, effect_name="EFFECT_HIT",
                           target=MOVE_TARGET["selected"]))


def tracked(*lines_per_turn):
    """A tracker export after the given turns (each a list of text lines)."""
    t = ConditionsTracker()
    for lines in lines_per_turn:
        for ln in lines:
            t.feed(ln)
        t.end_turn()
    return t.export()


def double(conds, foe_left="Marill", foe_right="Skarmory"):
    fs = field_state(left=mon("Gale", (110,)), right=mon("Knot", (110,)),
                     foe_left=mon(foe_left, (110, 113)), foe_right=mon(foe_right, (110, 113)))
    return preview(replace(fs, conditions=conds))


def foe_roll(out, pos):
    return next(r for r in out["theirs"][pos] if r["move"] == "Rollout")["vs"]["left"]


def test_turn_one_double_foe_rollout_is_x1_and_grows():
    r = foe_roll(double(ConditionsTracker().export()), "foe_left")
    assert r["power_assumed"] == "x1: its next use in a row" and r["grows_to"] > r["maxPct"]


def test_a_partners_move_between_does_not_break_the_chain():
    c = tracked(["Foe MARILL used Rollout!", "Foe SKARMORY used Wing Attack!"], ["Foe MARILL used Rollout!"])
    out = double(c)
    assert foe_roll(out, "foe_left")["power_assumed"] == "x4: its next use in a row"
    assert foe_roll(out, "foe_right")["power_assumed"] == "x1: its next use in a row"


def test_a_miss_ends_that_battlers_chain():
    c = tracked(["Foe MARILL used Rollout!"], ["Foe MARILL used Rollout!", "Foe MARILL's attack missed!"])
    assert foe_roll(double(c), "foe_left")["power_assumed"].startswith("x1:")


def test_a_faint_or_switch_restarts_only_that_battler():
    both = ["Foe MARILL used Rollout!", "Foe SKARMORY used Rollout!"]
    c = tracked(both, both, ["Foe MARILL fainted!"])
    assert c.by_name.get(("foe", "marill"), ("", 0))[1] == 0 and c.by_name[("foe", "skarmory")] == ("rollout", 2)
    out = double(c, foe_left="Sandshrew")                                      # the replacement: no chain
    assert foe_roll(out, "foe_left")["power_assumed"].startswith("x1:")
    assert foe_roll(out, "foe_right")["power_assumed"] == "x4: its next use in a row"
    c = tracked(both, both, ["YOUNGSTER JOEY withdrew MARILL!", "YOUNGSTER JOEY sent out SANDSHREW!"])
    out = double(c, foe_left="Sandshrew")
    assert foe_roll(out, "foe_left")["power_assumed"].startswith("x1:")
    assert foe_roll(out, "foe_right")["power_assumed"] == "x4: its next use in a row"


def test_two_foes_sharing_a_name_are_assumed_at_the_top_with_the_reason():
    c = tracked(["Foe MARILL used Rollout!"])
    r = foe_roll(double(c, foe_left="Marill", foe_right="Marill"), "foe_left")
    assert r["power_assumed"].startswith("x16:") and "share a name" in r["power_assumed"]


def test_a_restart_with_no_log_is_assumed_at_the_top_with_the_reason():
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.log_battle = lambda: None
    a._begin({"type": "battle_turn"})
    c = a.conditions.export()
    assert c.streak_why["foe"] == "a restart mid-battle with no log to replay"
    r = foe_roll(double(c), "foe_left")
    assert r["power_assumed"].startswith("x16:") and "a restart mid-battle with no log to replay" in r["power_assumed"]


def _single(conds):
    st = state(bmon(1, moves=(15,)), bmon(2, moves=(15,)))
    st.conditions = conds
    return battle_preview(st, T, FakeCalc())["theirs"][0]


def test_singles_known_rows_unchanged_and_unknown_rows_say_why():
    assert _single(Conditions(streak={"you": ("", 0), "foe": ("rollout", 2)}))["power_assumed"] == \
        "x4: its next use in a row"
    r = _single(conditions_from_state(state(bmon(1), bmon(2))))
    assert r["maxPct"] == 960 and r["power_assumed"].startswith("x16:") and "no battle text was read" in r["power_assumed"]
    t = ConditionsTracker()
    t.restore_note = "log incomplete"
    assert "misses some text" in _single(t.export())["power_assumed"]


def test_boss_matchup_foe_rollout_starts_at_x1_and_grows():
    boss = {"team": [foe("Makuhita", ["Rollout"], ability="Thick Fat")]}
    best = boss_matchup(boss, [member(51, "Tern", [12])], MatchupTables(), FakeCalc(), R9)[0]["vs"][0]["foe_best"]
    assert best["move"] == "Rollout" and best["power_assumed"] == "x1: its next use in a row"
    assert best["grows_to"] > best["maxPct"]


TWIN = "share a name"


def _actor():
    f = FakeBattle(seed_turn(), "act")
    return BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)


def _read(a, foe_left="Geodude", foe_right="Geodude", left="Gale", right="Knot", foe_right_hp=40):
    """The actor's doubles read (`_tracked` fills `twins`), then the preview of it."""
    fs = field_state(left=mon(left, (110,)), right=mon(right, (110,)), foe_left=mon(foe_left, (110, 113)),
                     foe_right=mon(foe_right, (110, 113), hp=foe_right_hp))
    return preview(a._tracked(fs))


def _feed(a, *lines):
    for ln in lines:
        a.conditions.feed(ln)
    a.conditions.end_turn()


def test_two_foes_sharing_a_name_read_by_the_actor_are_unknown():
    a = _actor()
    out = _read(a)
    assert ("foe", "geodude") in a.conditions.twins
    assert TWIN in foe_roll(out, "foe_left")["power_assumed"] and TWIN in foe_roll(out, "foe_right")["power_assumed"]


def test_a_twins_faint_keeps_the_survivors_chain_unknown():
    a = _actor()
    _read(a)
    _feed(a, "Foe GEODUDE used Rollout!", "Foe GEODUDE used Rollout!")
    _feed(a, "Foe GEODUDE fainted!")
    r = foe_roll(_read(a, foe_right_hp=0), "foe_left")                 # the survivor alone on the side
    assert TWIN in r["power_assumed"] and not r["power_assumed"].startswith("x1:")


def test_a_later_foe_of_another_name_is_tracked_and_the_twin_name_stays_unknown():
    a = _actor()
    _read(a)
    _feed(a, "Foe GEODUDE fainted!")
    _feed(a, "Foe ONIX used Rollout!")
    out = _read(a, foe_right="Onix")
    assert foe_roll(out, "foe_right")["power_assumed"] == "x2: its next use in a row"
    assert TWIN in foe_roll(out, "foe_left")["power_assumed"]


def test_a_new_battle_tracks_the_name_again():
    a = _actor()
    _read(a)
    a.conditions.reset()
    assert not a.conditions.twins
    _feed(a, "Foe GEODUDE used Rollout!")
    r = foe_roll(_read(a, foe_right="Onix"), "foe_left")
    assert r["power_assumed"] == "x2: its next use in a row"


def test_the_same_name_on_opposite_sides_is_not_a_twin():
    a = _actor()
    _feed(a, "Foe GEODUDE used Rollout!")
    out = _read(a, left="Geodude", foe_right="Onix")
    assert not a.conditions.twins
    assert foe_roll(out, "foe_left")["power_assumed"] == "x2: its next use in a row"


def test_two_of_ours_sharing_a_name_count_as_twins():
    a = _actor()
    _read(a, left="Tide", right="Tide", foe_right="Onix")
    assert a.conditions.twins == {("you", "tide")}


class PowerCalc(FakeCalc):
    def calc(self, a, d, m, field=None):
        return {**super().calc(a, d, m, field), "koChance": {"text": f"KO at {m['overrides']['basePower']}"}}


@pytest.mark.parametrize("side", ["you", "foe"])
@pytest.mark.parametrize("streak, locked, curl, times", [
    (("", 0), False, False, 1), (("", 0), False, True, 2),
    (("rollout", 1), True, False, 2), (("rollout", 1), True, True, 4), (("rollout", 4), True, False, 16),
    (("rollout", 4), True, True, 32),
    (("rollout", 3), False, False, 1), (("rollout", 3), False, True, 2),       # its miss page was not read
    (("rollout", 5), False, False, 1), (("rollout", 5), False, True, 2),       # the fifth hit ended it
    (None, False, False, 1)])
def test_rollout_numbers_are_those_of_the_very_next_use(side, streak, locked, curl, times):
    kw = {s: {"multiple_turns": locked} if s == side else {} for s in ("you", "foe")}
    st = state(bmon(1, moves=(15,), **kw["you"]), bmon(2, moves=(15,), **kw["foe"]))
    st.conditions = Conditions(streak={"you": ("", 0), "foe": ("", 0), side: streak})
    if curl:
        st.conditions.vol[side]["defense_curl"] = Entry()
    r = battle_preview(st, T, PowerCalc())["mine" if side == "you" else "theirs"][0]
    assert (r["minPct"], r["maxPct"], r["ko"]) == (51 * times, 60 * times, f"KO at {30 * times}")


@pytest.mark.parametrize("streak, volatile, least", [
    (("rollout", 3), {}, 8), (None, {}, 16), (None, {"multiple_turns": True}, 16),    # RAM says nothing, or locked
    # locked in, no hit counted: our own miss page, our "used" page lost, ended its chain in the text
    (("rollout", 0), {"multiple_turns": True}, 2)])
def test_a_foes_rollout_is_not_understated(streak, volatile, least):
    st = state(bmon(1), bmon(2, moves=(15,), **volatile))
    st.conditions = Conditions(streak={"you": ("", 0), "foe": streak})
    assert battle_preview(st, T, FakeCalc())["theirs"][0]["maxPct"] >= 60 * least


def test_a_foes_rollout_keeps_the_texts_chain_while_status2_is_not_confirmed():
    class Inferred(type(T)):
        profile = NS(symbols={"gBattleMons": NS(evidence=["inferred status2 (zero at discovery)"])}, mechanics={})
    st = state(bmon(1), bmon(2, moves=(15,), multiple_turns=False))
    st.conditions = Conditions(streak={"you": ("", 0), "foe": ("rollout", 3)})
    assert battle_preview(st, Inferred(), FakeCalc())["theirs"][0]["power_assumed"].startswith("x8")
