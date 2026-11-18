"""grind against a scripted battle game: stop conditions, the cap estimate, low HP, trainers, switching only in danger."""
from types import SimpleNamespace as NS

from pipeline.exec.grind import GrindMixin, exp_estimate
from tests.test_nuzlocke_engine import env, make_engine, st  # noqa: F401 - env is a fixture

SPECIES = {"1": {"growth_rate": "medium_fast", "exp_yield": 64}, "2": {"growth_rate": "medium_fast", "exp_yield": 64}}


def mon(p, level=9, exp=None, hp=30, mx=30, species=1, nick=None, moves=(45, 10, 52)):
    return NS(moves=list(moves) + [0], personality=p, species=species, level=level, exp=level ** 3 if exp is None else exp, hp=hp, max_hp=mx,
              nickname=nick or f"M{p}", is_egg=False)


class Sim(GrindMixin):
    """find_encounter starts a battle; two moves win it; a win gives every member `gain` exp (medium fast levels)."""

    def __init__(self, party, gain=100, foe_level=3, trainer_hint=False, species=SPECIES, hurt_per_battle=0):
        self.party, self.gain, self.foe_level, self.trainer_hint = party, gain, foe_level, trainer_hint
        self.hurt = hurt_per_battle
        self._species_cache = species
        self.calls, self.enemy, self.hits = [], None, 0
        self.profile = NS(rom_id="t")
        self.client = None

    def _state(self):
        return NS(mode="battle" if self.enemy else "overworld", party=self.party, enemy_party=[self.enemy] if self.enemy else None,
                  summary=lambda: {"mode": "battle" if self.enemy else "overworld"})

    def _is_trainer(self):
        return False

    MOVES = {10: "Scratch", 52: "Ember", 45: "Growl"}

    def _move_name(self, mid):
        return self.MOVES.get(mid)

    def find_encounter(self, method, max_steps=200, purpose=None, **kw):
        self.calls.append(("find_encounter", method, purpose))
        self.enemy, self.hits = mon(900, level=self.foe_level, species=2), 0
        return {"status": "done", "reason": "battle", "steps": 5}

    def turn(self):
        return {"status": "done", "reason": "turn", "steps": 1,
                "state_summary": {"mine": [{"move": "Growl", "status": True}, {"move": "Scratch", "pp": 30, "expected_pct": 40.0},
                                           {"move": "Ember", "pp": 25, "expected_pct": 120.0}]}}

    def battle_turn(self, action):
        self.calls.append(("battle_turn", dict(action)))
        if action.get("advance"):
            r = self.turn()
            if self.trainer_hint:
                r["hint"] = "Trainer Joey would like to battle!"
            return r
        if "move" in action:
            self.hits += 1
            if self.hits >= 2:
                self.enemy = None
                for m in self.party:
                    m.exp += self.gain
                    while m.exp >= (m.level + 1) ** 3:
                        m.level += 1
                for m in self.party:
                    m.hp = max(1, m.hp - self.hurt)
                return {"status": "done", "reason": "battle_won", "steps": 2}
            return self.turn()
        if action.get("run"):
            if getattr(self, "run_fails", False):       # "Can't escape!": the turn is spent, the battle goes on
                return self.turn() | {"hint": "Can't escape!"}
            self.enemy = None
            return {"status": "done", "reason": "ran", "steps": 1}
        if "switch" in action:
            self.party[0], self.party[action["switch"]] = self.party[action["switch"]], self.party[0]
            return self.turn()
        raise AssertionError(action)

    def names(self):
        return [c[0] if c[0] != "battle_turn" else next(iter(c[1])) for c in self.calls]


def test_stops_at_the_target_and_uses_the_best_damaging_move():
    g = Sim([mon(1, level=9, exp=729)])
    r = g.grind(target_level=10, cap=15)
    assert r["status"] == "done" and r["reason"] == "target_reached" and r["battles"] == 3
    assert r["levels"] == {"before": [9], "after": [10]}
    assert r["grind_event"]["type"] == "grind_session" and r["grind_event"]["battles"] == 3
    moves = [c[1]["move"] for c in g.calls if c[0] == "battle_turn" and "move" in c[1]]
    assert set(moves) == {2}                                                   # Ember: the highest expected damage, never Growl
    assert all(c[2] == "grind" for c in g.calls if c[0] == "find_encounter")
    assert not any("catch" in str(c) for c in g.calls)


def test_target_defaults_to_the_cap_and_is_clamped_to_it():
    g = Sim([mon(1, level=9, exp=729)], gain=2000)
    r = g.grind(target_level=50, cap=10)
    assert r["target"] == 10 and r["status"] == "done"


def test_grind_stops_below_cap():
    # the foe (yield 64, Lv. 20) would give far more than the 71 exp that remain to Lv. 10 -> a KO would pass the cap
    g = Sim([mon(1, level=9, exp=900)], foe_level=20)
    r = g.grind(target_level=12, cap=10)
    assert r["status"] == "done" and r["reason"] == "cap_limit" and r["battles"] == 0
    assert "run" in g.names() and "move" not in g.names()
    assert g.party[0].level == 9


def test_every_listed_member_counts_for_the_cap():
    low, high = mon(1, level=5, exp=125), mon(2, level=9, exp=990)
    g = Sim([low, high], foe_level=20)
    assert g.grind(cap=10)["reason"] == "cap_limit"                          # only the second would pass it
    g2 = Sim([mon(1, level=5, exp=125), mon(2, level=9, exp=990)], foe_level=20)
    assert g2.grind(cap=10, slots=[1], target_level=6)["reason"] == "cap_limit"   # unlisted members count too


def test_low_hp_returns_before_looking_for_a_battle():
    g = Sim([mon(1), mon(2, hp=10, mx=30, nick="Hurt")])
    r = g.grind(target_level=12, cap=15)
    assert r["status"] == "interrupted" and r["reason"] == "low_hp" and "Hurt" in r["hint"] and g.calls == []


def test_a_fainted_member_stops_grind_before_walking():
    # fainted in front, not buried yet: the game would send out slot 2 while grind took slot 1 for the lead
    g = Sim([mon(1, hp=0, nick="Gone"), mon(2)])
    r = g.grind(target_level=12, cap=15)
    assert r["status"] == "interrupted" and r["reason"] == "fainted_member" and "Gone" in r["hint"] and "bury" in r["hint"]
    assert g.calls == [] and r["steps"] == 0


def test_an_egg_at_0_hp_does_not_stop_grind():
    egg = mon(3, hp=0, mx=0)
    egg.is_egg = True
    g = Sim([mon(1, level=9, exp=729), egg])
    assert g.grind(target_level=10, cap=15)["reason"] == "target_reached"


def test_an_unreadable_party_slot_stops_grind_before_walking():
    g = Sim([mon(1), {"bad_checksum": True}])
    r = g.grind(target_level=12, cap=15)
    assert r["status"] == "interrupted" and r["reason"] == "party_unreadable" and g.calls == []


def test_the_lead_is_the_active_battler_not_slot_1():
    # slot 1 is hurt but slot 2 is the one on the field: no switch to the mon already out
    g = Sim([mon(1, hp=6, mx=30), mon(2)])
    g.battle = NS(_active_personality=lambda: 2)
    g.enemy = mon(900, species=2)
    assert g._grind_battle([g.party[1]], 15, {"steps": 0}) is None
    assert "switch" not in g.names() and "move" in g.names()


def test_low_hp_after_a_battle_stops_the_next_loop():
    g = Sim([mon(1, level=9, exp=729)], gain=10, hurt_per_battle=10)           # 30 -> 20 -> 10 hp
    r = g.grind(target_level=12, cap=15, max_battles=10)
    assert r["status"] == "interrupted" and r["reason"] == "low_hp" and r["battles"] == 2


def test_a_trainer_battle_stops_the_grind():
    g = Sim([mon(1)], trainer_hint=True)
    r = g.grind(target_level=12, cap=15)
    assert r["status"] == "interrupted" and r["reason"] == "trainer_battle" and "move" not in g.names()


def test_switch_only_when_the_lead_is_in_danger_and_someone_is_healthy():
    g = Sim([mon(1, hp=6, mx=30), mon(2)])
    g.enemy = mon(900, species=2)
    r = g._grind_battle([g.party[0]], 15, {"steps": 0})
    assert ("battle_turn", {"switch": 1}) in g.calls
    g2 = Sim([mon(1, hp=6, mx=30), mon(2, hp=5, mx=30)])
    g2.enemy = mon(900, species=2)
    out = g2._grind_battle([g2.party[0]], 15, {"steps": 0})
    assert out[:2] == ("interrupted", "low_hp") and "run" in g2.names() and "switch" not in g2.names()


def test_no_damaging_move_runs():
    g = Sim([mon(1)])
    g.turn = lambda: {"status": "done", "reason": "turn", "steps": 1, "state_summary": {"mine": [{"move": "Growl", "status": True}]}}
    r = g.grind(target_level=12, cap=15)
    assert r["status"] == "interrupted" and r["reason"] == "no_damaging_move" and "run" in g.names()


def test_without_exp_data_it_stops_at_target_minus_one():
    g = Sim([mon(1, level=9)], species={"1": {"growth_rate": "medium_fast"}})
    r = g.grind(target_level=10, cap=15)
    assert r["status"] == "done" and r["reason"] == "near_target" and r["battles"] == 0 and g.calls == []


def test_a_learn_move_prompt_is_not_answered():
    g = Sim([mon(1, level=9, exp=729)])
    orig = g.battle_turn

    def bt(action):
        if "move" in action and g.hits >= 1:
            g.calls.append(("battle_turn", dict(action)))
            return {"status": "interrupted", "reason": "choice_prompt", "hint": "wants to learn Ember", "steps": 1}
        return orig(action)
    g.battle_turn = bt
    r = g.grind(target_level=12, cap=15)
    assert r["status"] == "interrupted" and r["reason"] == "choice_prompt"
    assert not any(c[0] == "battle_turn" and set(c[1]) & {"answer", "forget"} for c in g.calls)


def test_bad_arguments_press_nothing():
    g = Sim([mon(1)])
    assert g.grind(slots=[3])["reason"] == "bad_slots" and g.grind(max_battles=0)["reason"] == "bad_max_battles" and g.calls == []


def test_exp_estimate_takes_the_larger_formula():
    assert exp_estimate(64, 3, 9) >= 64 * 3 // 7
    assert exp_estimate(64, 20, 9) > exp_estimate(64, 3, 9)


def test_area_unused_refusal_passes_through_the_engine(env):
    eng = make_engine(env)
    state = st(map_=(0, 16))                                                 # Route 101
    out = eng.check("grind", {"target_level": 12}, state)
    assert out.startswith("rule_blocked") and "still unused" in out
    eng.ledger.areas_used["route-101"] = "e000001"
    assert eng.check("grind", {"target_level": 12}, state) is None


def test_the_move_slot_comes_from_the_move_id_not_the_preview_index():
    # the lead's slots are [Ember, Scratch, Growl]; the preview lists them in another order
    g = Sim([mon(1, level=9, exp=729, moves=(52, 10, 45))])
    g.turn = lambda: {"status": "done", "reason": "turn", "steps": 1, "state_summary": {"mine": [
        {"move": "Growl", "status": True}, {"move": "Scratch", "pp": 30, "expected_pct": 40.0}, {"move": "Ember", "pp": 25, "expected_pct": 120.0}]}}
    g.grind(target_level=10, cap=15)
    moves = {c[1]["move"] for c in g.calls if c[0] == "battle_turn" and "move" in c[1]}
    assert moves == {0}                                                        # Ember is slot 0 on this Pokémon


def test_an_unmappable_move_runs_instead_of_guessing():
    g = Sim([mon(1, moves=(99, 98, 97))])
    r = g.grind(target_level=12, cap=15)
    assert r["status"] == "interrupted" and r["reason"] == "move_unknown" and "run" in g.names() and "move" not in g.names()


def test_cap_covers_unlisted_members_even_the_lead():
    g = Sim([mon(1, level=9, exp=990), mon(2, level=5, exp=125)], foe_level=20)
    r = g.grind(cap=10, slots=[2], target_level=6)
    assert r["status"] == "done" and r["reason"] == "cap_limit" and "move" not in g.names()


def test_a_switch_in_near_the_cap_is_protected():
    g = Sim([mon(1, hp=6, mx=30), mon(2, level=9, exp=990)], foe_level=20)
    g.enemy = mon(900, level=20, species=2)
    out = g._grind_battle([g.party[0]], 10, {"steps": 0})     # the bench member would pass the cap: no switch, no attack
    assert out[:2] == ("done", "cap_limit") and "switch" not in g.names() and "move" not in g.names()


def test_unknown_projection_runs():
    g = Sim([mon(1, level=9, exp=900)], species={})
    r = g.grind(cap=15, target_level=12)
    assert r["reason"] == "cap_unknown" and "run" in g.names() and "move" not in g.names()


def test_a_failed_run_at_the_cap_is_not_reported_as_ran():
    g = Sim([mon(1, level=9, exp=900)], foe_level=20)
    g.run_fails = True
    r = g.grind(target_level=12, cap=10)
    assert (r["status"], r["reason"]) == ("interrupted", "run_failed") and r["last"] == "turn"
    assert "over the cap" in r["hint"] and "Can't escape!" in r["hint"] and "still open" in r["hint"]
    assert r["grind_event"]["stopped"] == "interrupted/run_failed"
    assert g.names()[-1] == "run" and g.names().count("run") == 1 and "move" not in g.names()


def test_a_failed_run_at_low_hp_is_not_reported_as_ran():
    g = Sim([mon(1, hp=6, mx=30), mon(2, hp=5, mx=30)])
    g.enemy, g.run_fails = mon(900, species=2), True
    out = g._grind_battle([g.party[0]], 15, {"steps": 0})
    assert out[:2] == ("interrupted", "run_failed") and "in danger" in out[2] and out[3]["last"] == "turn"
    assert g.names()[-1] == "run" and g.names().count("run") == 1 and "switch" not in g.names()


def test_a_run_that_ends_with_an_unread_outcome_is_not_reported_as_still_open():
    # the battle ended but its text was missed ("Got away safely!" not captured): done/outcome_unknown
    g = Sim([mon(1, hp=6, mx=30), mon(2, hp=5, mx=30)])
    g.enemy = mon(900, species=2)
    real = g.battle_turn
    g.battle_turn = lambda a: {"status": "done", "reason": "outcome_unknown", "steps": 1} if a.get("run") else real(a)
    out = g._grind_battle([g.party[0]], 15, {"steps": 0})
    assert out[:2] == ("interrupted", "outcome_unknown") and out[3] == {"last": "outcome_unknown"}
    assert "still open" not in out[2] and "battle_turn" not in out[2] and "in danger" in out[2]


def test_a_run_with_an_unknown_battle_state_does_not_claim_the_battle_is_open():
    g = Sim([mon(1, hp=6, mx=30), mon(2, hp=5, mx=30)])
    g.enemy = mon(900, species=2)
    real = g.battle_turn
    g.battle_turn = lambda a: {"status": "failed", "reason": "timeout", "steps": 1} if a.get("run") else real(a)
    out = g._grind_battle([g.party[0]], 15, {"steps": 0})
    assert out[:2] == ("interrupted", "run_failed") and "still open" not in out[2] and "get_state" in out[2]


def test_a_switch_to_party_slot_0_off_the_field_is_accepted_by_the_actor():
    # after an earlier switch the active battler is party slot 2 (gPlayerParty keeps field order at the action
    # menu); it is in danger and only party[0] is healthy: grind proposes slot 0 and the actor's own rule takes it
    from pipeline.battle.actor import BattleActor
    g = Sim([mon(1), mon(2, hp=5, mx=30), mon(3, hp=6, mx=30)])
    g.active = 3
    g.battle = NS(_active_personality=lambda: g.active)
    g.enemy = mon(900, species=2)
    act = NS(_party=lambda: g.party)
    real = g.battle_turn

    def checked(a):
        if "switch" not in a:
            return real(a)
        g.calls.append(("battle_turn", dict(a)))
        bad = BattleActor._check_switch(act, a["switch"], g.active)
        if bad:
            return {"status": "failed", "reason": bad[0], "hint": bad[1], "steps": 0}
        g.active = g.party[a["switch"]].personality
        return g.turn()
    g.battle_turn = checked
    out = g._grind_battle([g.party[0]], 15, {"steps": 0})
    assert ("battle_turn", {"switch": 0}) in g.calls and out is None
    assert BattleActor._check_switch(act, 2, 3)[0] == "illegal_action"        # the active one, by personality
    assert BattleActor._check_switch(act, 0, None)[0] == "illegal_action"     # active unknown: slot 0 by position
