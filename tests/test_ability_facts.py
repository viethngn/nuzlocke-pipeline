"""Ability facts the damage calc applies only when told (audit A10): set from the battlers' RAM abilities and the
hit trackers' memory of what hit each battler since it came in, never from battle-text phrases."""
import shutil

import pytest

from pipeline.battle.conditions import conditions_from_state
from pipeline.battle.hits import HitMemory, HitTracker
from pipeline.battle.preview import battle_preview
from pipeline.battle.state import FieldState
from pipeline.calc.service import CALC_DIR, CalcService
from tests.test_conditions_preview import _party_mon
from tests.test_preview import MOVES, FakeTables, bmon, state

needs_calc = pytest.mark.skipif(shutil.which("node") is None or not (CALC_DIR / "node_modules").is_dir(),
                                reason="node/calc not installed")


class Tables(FakeTables):
    def move_id(self, name):
        return next((i for i, m in MOVES.items() if m.name.lower() == name.lower()), None)


T = Tables()


@pytest.fixture(scope="module")
def svc():
    s = CalcService()
    yield s
    s.close()


def mons(you_ability="Blaze", foe_ability="Blaze", you_moves=(1,), foe_moves=(2,)):
    me, foe = bmon(1, moves=you_moves, ability=you_ability), bmon(2, moves=foe_moves, ability=foe_ability)
    me.personality, foe.personality = 1, 2
    # bmon's flat 40s are below Combusken's IV-31 attacks at this level, which the preview now takes as the battle's own
    foe.stats.update(atk=45, spa=45)
    return me, foe


def with_memory(s, mem):
    s.conditions = conditions_from_state(s)
    s.conditions.hits = mem.export()
    return s


def memory(*hits):
    mem = HitMemory()
    mem.seen([("you", 1), ("foe", 2)], 1)
    for h in hits:
        mem.hit(*h)
    return mem


def test_tracker_remembers_hits_since_switch_in_and_forgets_a_battler_that_left():
    snap = {"you": {"personality": 1, "species": "Torchic", "nickname": "SPARK", "hp": 40},
            "foe": {"personality": 2, "species": "Combusken", "nickname": "COMBUSKEN", "hp": 40}}
    t = HitTracker()
    t.feed("SPARK used EMBER!", snap)
    t.take_hits()
    assert t.memory.export()["battlers"][2]["hit_by"] == [["EMBER", True]]
    t.feed("Foe COMBUSKEN fainted!", snap)
    t.feed("Go! foe", {**snap, "foe": {**snap["foe"], "personality": 3}})
    b = t.memory.export()
    assert 2 not in b["battlers"] and b["battlers"][3]["hit_by"] == [] and b["battlers"][3]["overlord"] == 1


@needs_calc
def test_foe_flash_fire_raises_its_fire_row_after_a_fire_hit_and_not_before(svc):
    before = battle_preview(with_memory(state(*mons(foe_ability="Flash Fire")), memory()), T, svc)
    after = battle_preview(with_memory(state(*mons(foe_ability="Flash Fire")), memory(("Ember", "you", 2))), T, svc)
    ratio = after["theirs"][0]["maxPct"] / before["theirs"][0]["maxPct"]
    assert 1.4 < ratio < 1.6


@needs_calc
def test_flash_fire_unsure_hit_is_on_for_the_foe_and_off_for_ours(svc):
    unsure = memory(("Ember", "you", None), ("Ember", "foe", None))     # a Fire move whose target is unknown
    base = battle_preview(with_memory(state(*mons(foe_ability="Flash Fire")), memory()), T, svc)
    foe = battle_preview(with_memory(state(*mons(foe_ability="Flash Fire")), unsure), T, svc)
    assert foe["theirs"][0]["maxPct"] > base["theirs"][0]["maxPct"] * 1.4
    ours_base = battle_preview(with_memory(state(*mons("Flash Fire", you_moves=(2,))), memory()), T, svc)
    ours = battle_preview(with_memory(state(*mons("Flash Fire", you_moves=(2,))), unsure), T, svc)
    assert ours["mine"][0]["maxPct"] == ours_base["mine"][0]["maxPct"]
    sure = battle_preview(with_memory(state(*mons("Flash Fire", you_moves=(2,))), memory(("Ember", "foe", 1))),
                          T, svc)
    assert sure["mine"][0]["maxPct"] > ours_base["mine"][0]["maxPct"] * 1.4


@needs_calc
def test_doubles_partner_power_spot_raises_the_row(svc):
    def row(ally_ability):
        me, foe = mons()
        ally, foe2 = bmon(1, ability=ally_ability), bmon(2)
        fs = FieldState(format="double", is_trainer=True, battlers=[me, foe, ally, foe2],
                        party_slots=[0, None, 1, None], two_opponents=False)
        return battle_preview(fs.pair(0, 1), T, svc, game_type="Doubles")["mine"][0]["maxPct"]
    assert 1.2 < row("Power Spot") / row("Blaze") < 1.4


@needs_calc
def test_foe_stakeout_doubles_a_switch_in_row(svc):
    def tackle(ability):
        me, foe = mons(foe_ability=ability, foe_moves=(1,))
        s = with_memory(state(me, foe), memory())
        s.conditions.turn = 5                     # our active came in long ago: no Stakeout on it
        p = battle_preview(s, T, svc, bench=[(1, _party_mon("TANK", 40, personality=9))])
        return p["theirs"][0]["maxPct"], p["switch_ins"][0]["theirs"][0]["maxPct"]
    plain_active, plain_in = tackle("Blaze")
    stake_active, stake_in = tackle("Stakeout")
    assert stake_active == plain_active and 1.9 < stake_in / plain_in < 2.1


@needs_calc
def test_tar_shot_doubles_fire_rows(svc):
    me, foe = mons(you_moves=(2,))
    base = battle_preview(state(me, foe), T, svc)["mine"][0]["maxPct"]
    foe.volatile = {"tar_shot": True}
    assert battle_preview(state(me, foe), T, svc)["mine"][0]["maxPct"] == round(base * 2, 2)


@needs_calc
def test_rivalry_opposite_genders_reduce_and_an_unread_gender_is_risk_averse(svc, monkeypatch):
    from dataclasses import replace

    from tests.test_preview import SPECIES
    for i in (1, 2):                                      # gendered species: None is an unread gender, not "N"
        monkeypatch.setitem(SPECIES, i, replace(SPECIES[i], gender_ratio=127))

    def pct(you_g, foe_g, side="mine"):
        me, foe = mons("Rivalry", "Rivalry", foe_moves=(1,))
        me.gender, foe.gender = you_g, foe_g
        return battle_preview(state(me, foe), T, svc)[side][0]["maxPct"]
    assert pct("M", "F") < pct("M", "M") * 0.75          # 0.75x vs 1.25x (0.6, rounded at low damage)
    assert pct("M", None) == pct("M", "F")                # ours vs an unread gender: the reduction
    assert pct("M", None, "theirs") == pct("M", "M", "theirs")   # the foe's vs ours: the boost
