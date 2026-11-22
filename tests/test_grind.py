"""grind against a scripted battle game: stop conditions, the cap estimate, low HP, trainers, switching only in danger."""
from copy import deepcopy
from fractions import Fraction
from types import SimpleNamespace as NS

from pipeline.exec.grind import GrindMixin, exp_bonus, exp_estimate
from tests.test_nuzlocke_engine import env, make_engine, st  # noqa: F401 - env is a fixture

SPECIES = {"1": {"growth_rate": "medium_fast", "exp_yield": 64}, "2": {"growth_rate": "medium_fast", "exp_yield": 64}}


def mon(p, level=9, exp=None, hp=30, mx=30, species=1, nick=None, moves=(45, 10, 52), pp=(40, 35, 25), status=0, ability=None):
    return NS(moves=list(moves) + [0], pp=list(pp) + [0], personality=p, species=species, level=level,
              exp=level ** 3 if exp is None else exp, hp=hp, max_hp=mx, nickname=nick or f"M{p}", is_egg=False,
              status=status, ability=ability)


CANDY = {"field_use_func": "0x08153B8D", "field_use": 1, "pocket": "Items"}
ITEMS = {14: {"id": 14, "name": "Antidote", "effect": {"cure": ["poison"]}, "hold_param": 0, "pocket": "Medicine"},
         21: {"id": 21, "name": "Full Heal", "effect": {"cure": ["poison", "burn", "freeze", "sleep", "paralysis", "confusion"]}, "hold_param": 0},
         58: {"id": 58, "name": "Rage Candy Bar", "effect": {"cure": ["sleep"]}, "hold_param": 0, "field_use_func": "0x08153A91"},
         102: {"id": 102, "name": "Rare Candy", "effect": {"level_up": True}, "hold_param": 0, **CANDY},
         **{103 + i: {"id": 103 + i, "name": f"Exp. Candy {sz}", "effect": {}, "hold_param": i + 1, **CANDY}
            for i, sz in enumerate(("XS", "S", "M", "L", "XL"))},
         108: {"id": 108, "name": "Dynamax Candy", "effect": {}, "hold_param": 0, "field_use_func": "0x08153BA9"}}
CANDY_EXP = {"Exp. Candy XS": 100, "Exp. Candy S": 800, "Exp. Candy M": 3000, "Exp. Candy L": 10000, "Exp. Candy XL": 30000}


class Sim(GrindMixin):
    """find_encounter starts a battle; two moves win it; a win gives every member `gain` exp (medium fast levels).
    The overworld has a bag (`bag` {name: qty}) whose candies use_item applies, party_order swaps, and an optional
    Exp. Share (`share`: what exp_share() returns; the toggle works unless `share_fails`)."""

    def __init__(self, party, gain=100, foe_level=3, trainer_hint=False, species=SPECIES, hurt_per_battle=0,
                 bag=None, items=ITEMS, share=None, share_fails=False):
        self.party, self.gain, self.foe_level, self.trainer_hint = party, gain, foe_level, trainer_hint
        self.hurt = hurt_per_battle
        self._species_cache = species
        self.calls, self.enemy, self.hits = [], None, 0
        self.profile = NS(rom_id="t")
        self.client = None
        self.bag, self.items = dict(bag or {}), items
        self.foe_hits = 10.0                   # the foe's best maxPct against whoever is in front
        self.frail = set()                     # personalities whose switch_ins row carries a warning
        self.bench_hits = {}                   # personality -> the foe's maxPct against it on its switch_ins row
        self.status_after_win = None           # (personality, status1) set when a battle is won
        if share is not None:
            self.share, self.share_fails = dict(share), share_fails
            self.exp_share = lambda: dict(self.share)
            self.set_exp_share = self._set_share

    def _set_share(self, on):
        self.calls.append(("set_exp_share", on))
        if self.share_fails:
            return {"status": "failed", "reason": "menu_desync"}
        was, self.share["on"] = self.share["on"], on
        return {"status": "done", "reason": "already" if was == on else "toggled"}

    def _item_table(self):
        return self.items

    def _bag_qty(self, rec):
        return self.bag.get(rec["name"], 0)

    def use_item(self, name, slot):
        self.calls.append(("use_item", name, slot))
        m = self.party[slot - 1]
        m.exp = (m.level + 1) ** 3 if name == "Rare Candy" else m.exp + CANDY_EXP[name]
        while m.exp >= (m.level + 1) ** 3:
            m.level += 1
        self.bag[name] -= 1
        return {"status": "done", "reason": "used", "steps": 4, "new_events": [{"type": "level_up", "level": m.level}],
                "item_event": {"type": "item_used", "item": name, "slot": slot, "personality": m.personality}}

    def party_order(self, a, b):
        self.calls.append(("party_order", a, b))
        self.party[a - 1], self.party[b - 1] = self.party[b - 1], self.party[a - 1]
        return {"status": "done", "reason": "reordered", "steps": 6}

    def battle_preview(self):
        self.calls.append(("battle_preview",))
        act = getattr(getattr(self, "battle", None), "_active_personality", lambda: None)()
        front = self.bench_hits.get(act if act is not None else self.party[0].personality, self.foe_hits)
        return {"theirs": [{"move": "Tackle", "maxPct": front, "critMaxPct": front * 1.5}],
                "switch_ins": [{"slot": i, "name": m.nickname, "theirs": [{"move": "Tackle", "maxPct": self.bench_hits.get(m.personality, self.foe_hits)}]}
                               | ({"warning": "one hit can KO it"} if m.personality in self.frail else {})
                               for i, m in enumerate(self.party) if m.hp > 0 and (m.personality != act if act is not None else i)]}

    def _state(self):
        # fresh objects on every read, as the real state reader builds them: identity (`is`) never matches across reads
        return NS(mode="battle" if self.enemy else "overworld", party=deepcopy(self.party), enemy_party=[self.enemy] if self.enemy else None,
                  summary=lambda: {"mode": "battle" if self.enemy else "overworld"})

    def _is_trainer(self):
        return False

    MOVES = {10: "Scratch", 52: "Ember", 45: "Growl"}
    CATEGORY = {10: 0, 52: 1, 45: 2}

    def _move_name(self, mid):
        return self.MOVES.get(mid)

    def _move_category(self, mid):
        return self.CATEGORY[mid]

    def _ability(self, m):
        return m.ability

    def find_encounter(self, method, max_steps=200, purpose=None, **kw):
        self.calls.append(("find_encounter", method, purpose))
        self.enemy, self.hits = mon(900, level=self.foe_level, species=2), 0
        self.fought = {self.party[0].personality}
        return {"status": "done", "reason": "battle", "steps": 5}

    def turn(self):
        return {"status": "done", "reason": "turn", "steps": 1,
                "state_summary": {"mine": [{"move": "Growl", "status": True}, {"move": "Scratch", "pp": 30, "maxPct": 45.0, "expected_pct": 40.0},
                                           {"move": "Ember", "pp": 25, "maxPct": 130.0, "expected_pct": 120.0}]}}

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
                share_off = getattr(self, "share", None) and self.share["on"] is False
                for m in self.party:
                    if share_off and m.personality not in getattr(self, "fought", ()):
                        continue                          # Exp. Share off: only the battlers gain
                    m.exp += self.gain
                    while m.exp >= (m.level + 1) ** 3:
                        m.level += 1
                for m in self.party:
                    m.hp = max(1, m.hp - self.hurt)
                    if self.status_after_win and m.personality == self.status_after_win[0]:
                        m.status = self.status_after_win[1]
                return {"status": "done", "reason": "battle_won", "steps": 2}
            return self.turn()
        if action.get("run"):
            if getattr(self, "run_fails", False):       # "Can't escape!": the turn is spent, the battle goes on
                return self.turn() | {"hint": "Can't escape!"}
            self.enemy = None
            return {"status": "done", "reason": "ran", "steps": 1}
        if "switch" in action:
            self.party[0], self.party[action["switch"]] = self.party[action["switch"]], self.party[0]
            self.fought = getattr(self, "fought", set()) | {self.party[0].personality}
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


def test_grind_never_leads_or_trains_an_egg():
    """Audit A11: an Egg named in `slots` is not trained, and never put in front as the lead."""
    egg = mon(3, level=1, exp=1, nick="EGG")
    egg.is_egg = True
    g = Sim([egg, mon(1, level=9, exp=729)])
    r = g.grind(target_level=10, cap=15, slots=[1, 2])
    assert r["reason"] == "target_reached" and [m["name"] for m in r["members"]] == ["M1"]
    assert g.calls[0] == ("party_order", 1, 2)                          # M1 put in front, never the Egg
    assert Sim([egg]).grind(slots=[1])["reason"] == "no_party"
    from pipeline.battle.actor import BattleActor
    bad = BattleActor._check_switch(NS(_party=lambda: [egg, mon(1)]), 0, 1)       # nor switched in
    assert bad[0] == "illegal_action" and "Egg" in bad[1]


def test_an_unreadable_party_slot_stops_grind_before_walking():
    g = Sim([mon(1), {"bad_checksum": True}])
    r = g.grind(target_level=12, cap=15)
    assert r["status"] == "interrupted" and r["reason"] == "party_unreadable" and g.calls == []


def test_the_lead_is_the_active_battler_not_slot_1():
    # slot 1 is hurt but slot 2 is the one on the field: no switch to the mon already out
    g = Sim([mon(1, hp=6, mx=30), mon(2)])
    g.battle = NS(_active_personality=lambda: 2)
    g.enemy = mon(900, species=2)
    assert g._grind_battle(15, {"steps": 0}) is None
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
    g.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
    r = g._grind_battle(15, {"steps": 0})
    assert ("battle_turn", {"switch": 1}) in g.calls
    g2 = Sim([mon(1, hp=6, mx=30), mon(2, hp=5, mx=30)])
    g2.enemy = mon(900, species=2)
    g2.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
    out = g2._grind_battle(15, {"steps": 0})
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


LUCKY = {470: {"id": 470, "name": "Lucky Egg", "pocket": "Items", "hold_effect_name": "LUCKY_EGG", "hold_param": 0, "effect": {}}}


def test_lucky_egg_and_a_trade_raise_the_estimate():
    """A14: a held Lucky Egg is 1.5x, an OT id other than the player's 1.5x (Gen 3) or 1.7x (expansion: the
    foreign-language bonus is assumed, the language is not read); an unreadable fact counts as present."""
    m = NS(level=10, held_item=0, ot_id=7, friendship=70)
    sp = {"evolutions": []}
    base = exp_bonus(m, sp, gen=9, items=LUCKY, player_id=7, bag={})
    assert base == 1
    assert exp_bonus(NS(**{**vars(m), "held_item": 470}), sp, gen=9, items=LUCKY, player_id=7, bag={}) == base * 3 / 2
    assert exp_bonus(m, sp, gen=3, items=LUCKY, player_id=8, bag={}) == base * 3 / 2
    assert exp_bonus(m, sp, gen=9, items=LUCKY, player_id=8, bag={}) == base * 17 / 10
    assert exp_bonus(NS(level=10), sp, gen=9, items=LUCKY, player_id=None, bag={}) > 3   # nothing readable: all assumed
    # the bonus multiplies the exp before the level scaling, exactly as the game does
    assert exp_estimate(54, 8, 15, gen=9, bonus=Fraction(3, 2)) == 72 and exp_estimate(54, 8, 15, gen=9) == 48


def test_exp_estimate_matches_the_logged_gains():
    """Item 106 / A14: gains read from the tides-04 save states and battle text (Seaglass, cap 15 at 0 badges)."""
    sea = {"kind": "soft", "at_cap_divisor": 2, "proven_caps": [15], "below_cap_boost": False}
    assert exp_estimate(54, 8, 15, gen=9, shared=True, cap=15, exp_cap=sea) == 12   # Bowline benched, Taillow Lv 8 (was 61)
    assert exp_estimate(60, 8, 15, gen=9, shared=True, cap=15, exp_cap=sea) == 14   # Geodude Lv 8: halved before the scaling
    assert exp_estimate(71, 12, 15, gen=9, cap=15, exp_cap=sea) == 69                # sent in at the cap, Lileep Lv 12
    assert exp_estimate(39, 3, 10, gen=9, shared=True, cap=15, exp_cap=sea) == 5     # benched 5 under the cap: no boost
    # a cap not proven in the logs, or no exp_cap record: no halving, and the boost under the cap is assumed
    assert exp_estimate(54, 8, 19, gen=9, cap=19, exp_cap=sea) == 36      # halved it would be 18
    assert exp_estimate(39, 3, 10, gen=9, shared=True, cap=15) == 10


def test_exp_estimate_matches_every_logged_catch():
    """A catch gives exp as a KO does (gen 9): the 9 catches of tides-03/04, gains from the battle text, levels from
    the battle_start events. tides-03 e000328: Tide Lv 6 caught Spearow Lv 3, gained 21 and grew to Lv 7."""
    sea = {"kind": "soft", "at_cap_divisor": 2, "proven_caps": [15], "below_cap_boost": False}
    for yield_, foe, me, got in [(56, 2, 6, 12), (52, 3, 6, 21), (64, 4, 7, 35), (56, 2, 7, 11), (54, 2, 7, 10),
                                 (60, 4, 11, 22), (59, 5, 9, 38), (57, 6, 10, 45), (55, 6, 10, 44)]:
        assert exp_estimate(yield_, foe, me, gen=9, cap=15, exp_cap=sea) == got


def test_grind_stops_before_a_lucky_egg_ko_passes_the_cap():
    def run(held):
        g = Sim([mon(1, level=9, exp=750)], gain=300, foe_level=20, species={"1": {**SPECIES["1"], "evolutions": []},
                                                                             "2": SPECIES["2"]}, items={**ITEMS, **LUCKY})
        g.profile = NS(rom_id="t", layout="expansion", mechanics={"gen": 9})
        g.party[0].held_item, g.party[0].ot_id, g.party[0].friendship = held, 7, 70
        read = g._state
        g._state = lambda: NS(**{**vars(read()), "player_id": 7})
        return g.grind(target_level=10, cap=10)
    assert run(0)["reason"] == "target_reached"          # 750 + 536 at most: Lv 10, not over the cap
    r = run(470)                                         # with the egg up to 804: Lv 11
    assert (r["status"], r["reason"], r["battles"]) == ("done", "cap_limit", 0)


def test_area_unused_refusal_passes_through_the_engine(env):
    eng = make_engine(env)
    state = st(map_=(0, 16))                                                 # Route 101
    out = eng.check("grind_battles", {}, state)
    assert out.startswith("rule_blocked") and "still unused" in out
    assert eng.check("grind", {"target_level": 12}, state) is None          # candies work anywhere: grind asks before battles
    eng.ledger.areas_used["route-101"] = "e000001"
    assert eng.check("grind_battles", {}, state) is None


def test_the_move_slot_comes_from_the_move_id_not_the_preview_index():
    # the lead's slots are [Ember, Scratch, Growl]; the preview lists them in another order
    g = Sim([mon(1, level=9, exp=729, moves=(52, 10, 45))])
    g.turn = lambda: {"status": "done", "reason": "turn", "steps": 1, "state_summary": {"mine": [
        {"move": "Growl", "status": True}, {"move": "Scratch", "pp": 30, "maxPct": 45.0, "expected_pct": 40.0},
        {"move": "Ember", "pp": 25, "maxPct": 130.0, "expected_pct": 120.0}]}}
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
    out = g._grind_battle(10, {"steps": 0})     # the bench member would pass the cap: no switch, no attack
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
    g.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
    out = g._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "run_failed") and "in danger" in out[2] and out[3]["last"] == "turn"
    assert g.names()[-1] == "run" and g.names().count("run") == 1 and "switch" not in g.names()


def test_a_run_that_ends_with_an_unread_outcome_is_not_reported_as_still_open():
    # the battle ended but its text was missed ("Got away safely!" not captured): done/outcome_unknown
    g = Sim([mon(1, hp=6, mx=30), mon(2, hp=5, mx=30)])
    g.enemy = mon(900, species=2)
    g.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
    real = g.battle_turn
    g.battle_turn = lambda a: {"status": "done", "reason": "outcome_unknown", "steps": 1} if a.get("run") else real(a)
    out = g._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "outcome_unknown") and out[3] == {"last": "outcome_unknown"}
    assert "still open" not in out[2] and "battle_turn" not in out[2] and "in danger" in out[2]


def test_a_run_with_an_unknown_battle_state_does_not_claim_the_battle_is_open():
    g = Sim([mon(1, hp=6, mx=30), mon(2, hp=5, mx=30)])
    g.enemy = mon(900, species=2)
    g.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
    real = g.battle_turn
    g.battle_turn = lambda a: {"status": "failed", "reason": "timeout", "steps": 1} if a.get("run") else real(a)
    out = g._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "run_failed") and "still open" not in out[2] and "get_state" in out[2]


def test_a_switch_to_party_slot_0_off_the_field_is_accepted_by_the_actor():
    # after an earlier switch the active battler is party slot 2 (gPlayerParty keeps field order at the action
    # menu); it is in danger and only party[0] is healthy: grind proposes slot 0 and the actor's own rule takes it
    from pipeline.battle.actor import BattleActor
    g = Sim([mon(1), mon(2, hp=5, mx=30), mon(3, hp=6, mx=30)])
    g.active = 3
    g.battle = NS(_active_personality=lambda: g.active)
    g.enemy = mon(900, species=2)
    g.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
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
    out = g._grind_battle(15, {"steps": 0})
    assert ("battle_turn", {"switch": 0}) in g.calls and out is None
    assert BattleActor._check_switch(act, 2, 3)[0] == "illegal_action"        # the active one, by personality
    assert BattleActor._check_switch(act, 0, None)[0] == "illegal_action"     # active unknown: slot 0 by position


# -- the owner's method order: Exp. Candies, Rare Candies, Exp. Share on, target in front ----------------------

SHARE_OFF = {"have": True, "on": False, "kind": "party", "source": "test"}


def uses(g):
    return [c[1] for c in g.calls if c[0] == "use_item"]


def test_exp_candies_first_and_only_as_many_as_fit_under_the_cap():
    # Lv. 9 (729 exp), target clamped to the cap 10 (1000), never past 1330: S (800) would pass it, so three XS
    g = Sim([mon(1, level=9, exp=729)], bag={"Exp. Candy XS": 50, "Exp. Candy S": 3, "Rare Candy": 5})
    r = g.grind(target_level=12, cap=10)
    assert (r["status"], r["reason"]) == ("done", "target_reached")
    assert uses(g) == ["Exp. Candy XS"] * 3 and g.bag["Exp. Candy XS"] == 47 and g.bag["Rare Candy"] == 5
    assert g.party[0].level == 10 and g.party[0].exp == 1029 and "find_encounter" not in g.names()
    m = r["members"][0]
    assert m["used"] == ["exp_candy"] and m["before"] == 9 and m["after"] == 10 and m["gained_exp"] == 300
    assert r["items_used"] == {"Exp. Candy XS": 3} and r["grind_event"]["items_used"] == {"Exp. Candy XS": 3}
    # each candy is handed to the recorder as its use_item's own item_event (logged as item_used, as a direct use is)
    assert r["item_events"] == [{"type": "item_used", "item": "Exp. Candy XS", "slot": 1, "personality": 1}] * 3


def test_the_largest_candy_that_stays_under_the_target_goes_first():
    g = Sim([mon(1, level=9, exp=729)], bag={"Exp. Candy XS": 20, "Exp. Candy S": 5, "Exp. Candy M": 1})
    g.grind(target_level=12, cap=12)                       # 999 to go: S, then XS, XS; M (3000) passes the cap
    assert uses(g) == ["Exp. Candy S", "Exp. Candy XS", "Exp. Candy XS"] and g.party[0].level == 12


def test_rare_candy_after_exp_candies_and_only_whole_levels():
    g = Sim([mon(1, level=9, exp=729)], bag={"Exp. Candy XS": 1, "Rare Candy": 5})
    r = g.grind(target_level=11, cap=15)
    assert uses(g) == ["Exp. Candy XS", "Rare Candy", "Rare Candy"] and g.party[0].level == 11
    assert r["members"][0]["used"] == ["exp_candy", "rare_candy"] and g.bag["Rare Candy"] == 3


def test_a_rom_without_exp_candies_says_so():
    items = {k: v for k, v in ITEMS.items() if not v["name"].startswith("Exp.")}
    g = Sim([mon(1, level=9, exp=729)], bag={"Rare Candy": 1}, items=items)
    r = g.grind(target_level=10, cap=15)
    assert r["members"][0]["skipped"]["exp_candy"] == "no_exp_candy_in_rom" and uses(g) == ["Rare Candy"]


def test_a_rules_refusal_of_a_candy_skips_it_and_battles_on_an_unused_area_are_refused():
    g = Sim([mon(1, level=9, exp=729)], bag={"Rare Candy": 3})
    asked = []

    def check(tool, args):
        asked.append(tool)
        if tool == "grind_party":
            return None
        return "rule_blocked: banned" if tool == "use_item" else "rule_blocked: this area's encounter is still unused"
    r = g.grind(target_level=12, cap=15, check=check)
    assert (r["status"], r["reason"]) == ("failed", "rule_blocked") and "still unused" in r["hint"]
    assert asked == ["grind_party", "use_item", "grind_battles"] and uses(g) == [] and "find_encounter" not in g.names()
    assert r["members"][0]["skipped"]["rare_candy"] == "rule_blocked"


def test_no_candies_exp_share_on_strongest_in_front_and_order_restored():
    weak, strong = mon(1, level=5, exp=125), mon(2, level=14, exp=2744)
    g = Sim([weak, strong], share=SHARE_OFF)
    r = g.grind(target_level=6, cap=20)
    assert (r["status"], r["reason"]) == ("done", "target_reached") and weak.level == 6
    first = g.names().index("find_encounter")
    assert g.calls[:first] == [("set_exp_share", True), ("party_order", 1, 2)]   # share on, the strong one leads
    assert g.calls[-2:] == [("party_order", 1, 2), ("set_exp_share", False)]     # order and share put back
    assert [m.personality for m in g.party] == [1, 2] and g.share["on"] is False
    assert r["restored"] == {"party_order": True, "exp_share": True}
    m = r["members"][0]
    assert m["used"] == ["exp_share"] and m["skipped"] == {"exp_candy": "none_in_bag", "rare_candy": "none_in_bag"}


def test_with_nobody_else_under_the_cap_method_3_is_skipped_saying_who_is_at_the_cap():
    weak, strong = mon(1, level=5, exp=125, nick="Buoybell"), mon(2, level=10, exp=1320, nick="Bowline")
    g = Sim([strong, weak], share=dict(SHARE_OFF, on=True))
    r = g.grind(target_level=6, cap=10)
    assert (r["status"], r["reason"]) == ("done", "target_reached") and weak.level == 6 and strong.level == 10
    assert g.calls[0] == ("set_exp_share", False) and g.calls[1] == ("party_order", 1, 2)
    assert g.calls[-1] == ("set_exp_share", True) and [m.personality for m in g.party] == [2, 1]
    m = r["members"][0]
    assert m["used"] == ["target_lead"]
    assert m["skipped"]["exp_share"] == ("skipped: nobody but Buoybell is under the cap 10 to lead with the Exp. Share "
                                         "on (Bowline (Lv. 10) at the cap); method 4 (Exp. Share off, the member to "
                                         "train in front) was used instead")


def test_a_capped_member_that_a_shared_ko_would_pass_ends_method_3_and_the_reason_names_it():
    weak, mid = mon(1, level=5, exp=125, nick="Buoybell"), mon(3, level=8, exp=512, nick="Whirlpool")
    capped = mon(2, level=10, exp=1320, nick="Bowline")                    # 11 exp from Lv. 11
    g = Sim([capped, mid, weak], share=dict(SHARE_OFF, on=True))
    r = g.grind(slots=[3], target_level=6, cap=10, keep_capped=True)
    assert (r["status"], r["reason"]) == ("done", "target_reached") and weak.level == 6 and capped.level == 10
    # method 3: Whirlpool leads with the share on; the projection sees Bowline pass the cap: ran, then method 4
    assert g.calls[0] == ("party_order", 1, 2) and g.names()[1:4] == ["find_encounter", "advance", "run"]
    assert ("set_exp_share", False) in g.calls and g.calls[-1] == ("set_exp_share", True)
    m = r["members"][0]
    assert m["used"] == ["exp_share", "target_lead"]
    assert m["skipped"]["exp_share"] == ("stopped: with the Exp. Share on, a KO would take Bowline (Lv. 10) to Lv. 11, "
                                         "over the cap 10: ran; method 4 (Exp. Share off, the member to train in "
                                         "front) was used instead")


def test_keep_capped_a_member_at_the_cap_never_skips_method_3_for_the_others():
    # tides-04: Bowline at the cap 15, Whirlpool Lv. 12 and Barnacle Lv. 10 to train: Whirlpool leads with the share on
    capped = mon(3, level=20, exp=8000, nick="Bowline")                 # 1261 exp of room at its cap level
    whirl, barn = mon(1, level=9, exp=729, nick="Whirlpool"), mon(2, level=6, exp=216, nick="Barnacle")
    g = Sim([whirl, barn, capped], share=dict(SHARE_OFF, on=True), gain=60)
    r = g.grind(slots=[1, 2], target_level=10, cap=20, keep_capped=True)
    assert (r["status"], r["reason"]) == ("done", "target_reached") and capped.level == 20 and capped.exp == 8840
    assert not any(c[0] in ("set_exp_share", "party_order") for c in g.calls)     # Whirlpool already leads
    assert [m["used"] for m in r["members"]] == [["exp_share"], ["exp_share"]]
    assert "exp_share" not in r["members"][1]["skipped"] and r["battles"] == 14
    assert r["members"][1]["exp_per_battle"] == 60.0 and r["grind_event"]["exp_per_battle"]["Barnacle"] == 60.0


def test_restored_reports_what_it_reads_and_the_calls_that_fix_it_outside_the_overworld():
    weak, strong = mon(1, level=5, exp=125, nick="Buoybell"), mon(2, level=14, exp=2744, nick="Bowline")
    g = Sim([weak, strong], share=SHARE_OFF, trainer_hint=True)       # the stop leaves grind in a battle
    r = g.grind(target_level=6, cap=20)
    assert r["reason"] == "trainer_battle" and "party_order" not in [c[0] for c in g.calls[2:]]
    assert r["restored"] == {
        "party_order": False, "exp_share": False,
        "found": {"party_order": ["Buoybell", "Bowline"], "exp_share": False},
        "now": {"party_order": ["Bowline", "Buoybell"], "exp_share": True},
        "fix": ["party_order(0, 1)", "set_exp_share(False)"], "why": r["restored"]["why"]}
    assert "not in the overworld (battle)" in r["restored"]["why"]


def test_restored_exp_share_is_read_back_not_taken_from_the_toggle_result():
    g = Sim([mon(1, level=5, exp=125), mon(2, level=14, exp=2744)], share=SHARE_OFF)
    toggle = g.set_exp_share

    def flaky(on):                       # the game turns it off but the read-back step reports a failure
        toggle(on)
        return {"status": "failed", "reason": "unverified"} if on is False else {"status": "done", "reason": "toggled"}
    g.set_exp_share = flaky
    r = g.grind(target_level=6, cap=20)
    assert g.share["on"] is False and r["restored"] == {"party_order": True, "exp_share": True}


def test_a_target_that_can_be_one_shot_leads_and_switches_on_turn_one():
    weak, strong = mon(1, level=5, exp=125), mon(2, level=14, exp=2744)
    g = Sim([weak, strong], share=SHARE_OFF)
    g.foe_hits, g.bench_hits = 120.0, {2: 10.0}                            # one Tackle takes 36 of its 30 HP, 3 of the strong one's
    r = g.grind(target_level=6, cap=14)
    assert r["reason"] == "target_reached" and weak.level == 6
    battle = g.names()[g.names().index("find_encounter"):]
    assert battle[:4] == ["find_encounter", "advance", "battle_preview", "switch"] and "move" in battle
    assert ("battle_turn", {"switch": 1}) in g.calls and [m.personality for m in g.party] == [1, 2]


def test_a_target_that_can_be_one_shot_with_nobody_safe_runs():
    g = Sim([mon(1, level=5, exp=125), mon(2, level=14, exp=2744)], share=SHARE_OFF)
    g.foe_hits, g.frail = 120.0, {2}
    r = g.grind(target_level=6, cap=14)
    assert (r["status"], r["reason"]) == ("done", "target_can_be_one_shot") and "switch" not in g.names()
    assert "move" not in g.names() and r["members"][0]["skipped"]["target_lead"] == "target_can_be_one_shot"


def test_exp_share_unknown_skips_method_3_and_keeps_the_whole_party_cap_check():
    weak, strong = mon(1, level=5, exp=125), mon(2, level=10, exp=1320)
    for share in ({"have": True, "on": None, "kind": "unknown", "source": "test"}, None):
        g = Sim([weak, strong], share=share)
        r = g.grind(target_level=6, cap=10, keep_capped=True)
        assert (r["status"], r["reason"]) == ("done", "cap_limit") and "move" not in g.names()   # strong could pass
        assert not any(c[0] == "set_exp_share" for c in g.calls)
        assert r["members"][0]["skipped"]["exp_share"] == "exp_share_unknown"
        assert r["members"][0]["skipped"]["target_lead"] == "exp_share_unknown"


def test_a_held_exp_share_skips_method_3_with_that_reason():
    g = Sim([mon(1, level=5, exp=125), mon(2, level=14, exp=2744)], share={"have": True, "on": None, "kind": "held", "source": "t"})
    r = g.grind(target_level=6, cap=20)
    assert r["reason"] == "target_reached" and r["members"][0]["skipped"]["exp_share"] == "exp_share_held"


def test_one_shot_reads_the_preview_and_never_guesses_safe():
    from pipeline.exec.grind import one_shot
    m = mon(1, hp=20, mx=40)
    assert not one_shot({"theirs": [{"maxPct": 40.0, "critMaxPct": 48.0}]}, m)
    assert one_shot({"theirs": [{"maxPct": 40.0, "critMaxPct": 50.0}]}, m)        # a crit takes 20
    assert not one_shot({"theirs": [{"maxPct": 90.0, "blocked": "immune"}]}, m)
    assert one_shot({"error": "no battle"}, m) and one_shot({"theirs": [{"damage": "unknown"}]}, m)
    assert one_shot({"theirs": [{"move": "Ember", "error": "calc failed"}]}, m)                # unknown, not safe
    assert not one_shot({"theirs": [{"maxPct": 0, "critMaxPct": 0, "no_effect": "ability: Water Absorb"}]}, m)
    assert one_shot({"theirs": [{"maxPct": 40.0, "critMaxPct": 45.0, "could_be_up_to": 60.0}]}, m)   # the bound counts
    assert one_shot({"theirs": [{"maxPct": 30.0, "critMaxPct": 45.0, "crit_could_be_up_to": 67.5}]}, m)


def test_grind_never_picks_a_move_that_does_nothing():
    g = Sim([mon(1)])
    g.turn = lambda: {"status": "done", "reason": "turn", "steps": 1, "state_summary": {"mine": [
        {"move": "Scratch", "pp": 30, "expected_pct": 0.0, "no_effect": "type immunity: Normal does not affect Ghost"}]}}
    r = g.grind(target_level=12, cap=15)
    assert r["reason"] == "no_damaging_move" and "move" not in g.names()


# -- live-run items 62/63: who may be switched in, no PP, a statused member -----------------------------------

PSN, TOX, BRN, PAR, SLP2 = 1 << 3, 1 << 7, 1 << 4, 1 << 6, 2


def test_a_danger_switch_never_takes_a_member_with_a_switch_in_warning():
    # Exp. Share method (no guard): the lead is low, the bench is a Lv 2 the foe can one-shot -> run, no switch
    g = Sim([mon(1, level=14, hp=6, mx=30), mon(2, level=2, hp=14, mx=14, nick="Driftwood")])
    g.enemy, g.frail = mon(900, level=4, species=2), {2}
    g.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
    out = g._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "low_hp") and "switch" not in g.names() and "run" in g.names()


def test_a_danger_switch_never_takes_a_member_the_strongest_hit_would_leave_in_danger():
    # no warning, but 80% of 14 HP leaves 2.8: under DANGER_HP -> not a safe switch-in
    g = Sim([mon(1, level=14, hp=6, mx=30), mon(2, level=2, hp=14, mx=14)])
    g.enemy, g.bench_hits = mon(900, level=4, species=2), {2: 80.0}
    g.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
    out = g._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "low_hp") and "switch" not in g.names()
    # the turn-one switch for a guarded target follows the same rule
    g2 = Sim([mon(1, level=5, exp=125), mon(2, level=14, exp=2744)])
    g2.enemy, g2.foe_hits, g2.bench_hits = mon(900, level=4, species=2), 120.0, {2: 80.0}
    out = g2._grind_battle(14, {"steps": 0}, guard={1})
    assert out[:2] == ("done", "target_can_be_one_shot") and "switch" not in g2.names()


def test_a_member_with_no_pp_in_its_damaging_moves_stops_before_walking():
    g = Sim([mon(1, level=9, exp=729, pp=(40, 0, 0), nick="Bowline")])
    r = g.grind(target_level=10, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "no_pp") and "Bowline" in r["hint"] and "Center" in r["hint"]
    assert "find_encounter" not in g.names() and r["restored"] == {"party_order": True, "exp_share": True}


def test_no_pp_mid_battle_runs_and_never_struggles():
    g = Sim([mon(1)])
    g.turn = lambda: {"status": "done", "reason": "turn", "steps": 1, "state_summary": {"mine": [
        {"move": "Growl", "status": True}, {"move": "Scratch", "pp": 0, "maxPct": 45.0, "expected_pct": 40.0},
        {"move": "Ember", "pp": 25, "maxPct": 130.0, "expected_pct": 120.0, "blocked": "Disabled"}]}}
    g.enemy = mon(900, species=2)
    out = g._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "no_pp") and "move" not in g.names() and "run" in g.names()
    g.turn = lambda: {"status": "done", "reason": "turn", "steps": 1, "state_summary": {"mine": [
        {"move": "Scratch", "pp": 30, "maxPct": 0.0, "expected_pct": 0.0}]}}         # no effect on this foe
    g.calls, g.enemy = [], mon(900, species=2)
    out = g._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "no_damaging_move") and "move" not in g.names()


def test_a_poisoned_lead_stops_with_status_and_names_the_cure_in_the_bag():
    g = Sim([mon(1, level=9, exp=729, status=PSN, nick="Bowline")], bag={"Antidote": 2, "Full Heal": 1})
    r = g.grind(target_level=10, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "status") and "find_encounter" not in g.names()
    assert "Bowline" in r["hint"] and "poisoned" in r["hint"] and "Antidote" in r["hint"]
    g2 = Sim([mon(1, level=9, exp=729, status=SLP2, nick="Bowline")])
    r2 = g2.grind(target_level=10, cap=15)
    assert r2["reason"] == "status" and "asleep" in r2["hint"] and "Center" in r2["hint"]


def test_a_status_taken_in_battle_finishes_that_battle_then_stops_and_restores():
    weak, strong = mon(1, level=5, exp=125), mon(2, level=14, exp=2744, nick="Bowline")
    g = Sim([weak, strong], share=SHARE_OFF, gain=10)
    g.status_after_win = (2, PAR)
    r = g.grind(target_level=7, cap=20)
    assert (r["status"], r["reason"]) == ("interrupted", "status") and r["battles"] == 1 and "paralyzed" in r["hint"]
    assert [m.personality for m in g.party] == [1, 2] and g.share["on"] is False
    assert r["restored"] == {"party_order": True, "exp_share": True} and r["members"][0]["used"] == ["exp_share"]


def test_status_stops_by_default_with_the_ability_fact_and_the_allow_status_advice():
    # the owner's ruling: the tool states what the ability does, the player decides (no built-in Poison Heal exception)
    g = Sim([mon(1, level=9, exp=729, status=TOX, ability="Poison Heal", nick="Barnacle")], bag={"Antidote": 1})
    r = g.grind(target_level=10, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "status") and "find_encounter" not in g.names()
    assert "Poison Heal: heals 1/8 of its max HP" in r["hint"] and "Antidote" in r["hint"] and "allow_status=True" in r["hint"]
    r = Sim([mon(1, level=9, exp=729, status=BRN, ability="Guts")]).grind(target_level=10, cap=15)
    assert "Guts: Attack x1.5" in r["hint"] and "the burn still costs HP each turn" in r["hint"]
    r = Sim([mon(1, level=9, exp=729, status=PAR, ability="Magic Guard")]).grind(target_level=10, cap=15)
    assert r["reason"] == "status" and "Magic Guard" not in r["hint"]          # Magic Guard does nothing with paralysis


def test_allow_status_trains_with_a_poison_it_had_and_stops_on_a_new_burn():
    g = Sim([mon(1, level=9, exp=729, status=PSN, ability="Poison Heal")])
    r = g.grind(target_level=10, cap=15, allow_status=True)
    assert (r["status"], r["reason"]) == ("done", "target_reached") and r["goal"]["allow_status"] is True
    weak, strong = mon(1, level=5, exp=125, status=PSN), mon(2, level=14, exp=2744, nick="Bowline")
    g = Sim([weak, strong], share=SHARE_OFF, gain=10)
    g.status_after_win = (2, BRN)
    r = g.grind(target_level=7, cap=20, allow_status=True)
    assert (r["status"], r["reason"]) == ("interrupted", "status") and r["battles"] == 1
    assert "Bowline is burned" in r["hint"] and "allow_status=True" in r["hint"]


def test_an_asleep_lead_stops_even_with_allow_status():
    g = Sim([mon(1, level=9, exp=729, status=SLP2, nick="Bowline")])
    r = g.grind(target_level=10, cap=15, allow_status=True)
    assert (r["status"], r["reason"]) == ("interrupted", "status") and "find_encounter" not in g.names()
    assert "asleep" in r["hint"] and "allow_status=True does not apply" in r["hint"] and "cannot act" in r["hint"]


def test_a_statused_or_ppless_member_is_never_a_switch_in():
    g = Sim([mon(1, level=14, hp=6, mx=30), mon(2, status=PSN), mon(3, pp=(40, 0, 0))])
    g.enemy = mon(900, level=4, species=2)
    g.foe_hits = 30.0                                  # one hit (a crit: 45%) can KO the lead at 6/30
    out = g._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "low_hp") and "switch" not in g.names()


def _engine_check(eng, g):
    """grind's check as the MCP wrapper builds it: the engine judging the Sim's current party."""
    return lambda tool, a: eng.check(tool, a, st(map_=(0, 16), party=g.party))


def test_a_dead_by_the_rules_member_at_full_hp_stops_grind_before_any_press(env):
    # tides-04: a nurse revived a dead Wingull to full HP; grind must not train it, lead with it or switch it in
    eng = make_engine(env)
    eng.ledger.areas_used["route-101"] = "e000001"
    eng.ledger.dead[2] = "e000009"
    g = Sim([mon(1, level=9, exp=729), mon(2, level=12, nick="Wingull")], bag={"Rare Candy": 3})
    r = g.grind(target_level=12, cap=15, check=_engine_check(eng, g))
    assert (r["status"], r["reason"]) == ("interrupted", "fainted_member") and g.calls == [] and r["steps"] == 0
    assert "Wingull (slot 1)" in r["hint"] and "bury it (slot 1), then call grind again" in r["hint"]
    g.party.pop()                                                            # buried: grind runs
    r = g.grind(target_level=12, cap=15, check=_engine_check(eng, g))
    assert r["reason"] == "target_reached" and "use_item" in g.names()


def test_the_engine_is_asked_again_before_every_battle(env):
    eng = make_engine(env)
    eng.ledger.areas_used["route-101"] = "e000001"
    g = Sim([mon(1, level=9, exp=729), mon(2, level=9, exp=729, nick="Wingull")], gain=10)
    real = _engine_check(eng, g)

    def check(tool, a):
        if g.names().count("find_encounter") == 1:
            eng.ledger.dead[2] = "e000009"                                 # dead by the rules, HP still read above 0
        return real(tool, a)
    r = g.grind(target_level=12, cap=15, check=check)
    assert r["reason"] == "fainted_member" and r["battles"] == 1 and "Wingull (slot 1)" in r["hint"]


def test_without_an_engine_a_member_with_hp_is_trained():
    g = Sim([mon(1, level=9, exp=729), mon(2, level=9, exp=729)])
    assert g.grind(target_level=10, cap=15)["reason"] == "target_reached"


# -- audit A1: every lead, every turn, is checked against a one-hit KO --------------------------------------------

def test_an_exp_share_lead_a_foe_hit_can_ko_is_never_left_in():
    # method 3 (no guard): a lead at 12/30 against a 60% hit; grind used to attack twice without a preview
    g = Sim([mon(1, level=14, hp=12, mx=30), mon(2, level=12)])
    g.enemy, g.foe_hits, g.bench_hits = mon(900, level=4, species=2), 60.0, {2: 10.0}
    g._grind_battle(15, {"steps": 0})
    assert g.names()[1:3] == ["battle_preview", "switch"]
    g2 = Sim([mon(1, level=14, hp=12, mx=30)])
    g2.enemy, g2.foe_hits = mon(900, level=4, species=2), 60.0
    out = g2._grind_battle(15, {"steps": 0})
    assert out[:2] == ("interrupted", "low_hp") and "move" not in g2.names() and g2.names()[-1] == "run"


def test_a_danger_switch_judges_the_switch_in_by_the_bound_and_its_hp_after_entry_hazards():
    # the bench member at 30/30 against a 50% hit keeps 50%: safe; a 75% bound or 7 HP of Stealth Rock leave < 30%
    for extra, ok in (({}, True), ({"could_be_up_to": 75.0}, False), ({"entry": {"damage": 7}}, False)):
        g = Sim([mon(1, level=14, hp=12, mx=30), mon(2, level=12)])
        g.enemy, g.foe_hits, g.bench_hits = mon(900, level=4, species=2), 60.0, {2: 50.0}
        real = g.battle_preview

        def pv(real=real, extra=extra):
            p = real()
            for row in p["switch_ins"]:
                if "entry" in extra:
                    row["entry"] = extra["entry"]
                else:
                    row["theirs"][0].update(extra)
            return p
        g.battle_preview = pv
        g._grind_battle(15, {"steps": 0})
        assert (("battle_turn", {"switch": 1}) in g.calls) is ok, extra


def test_a_switch_in_left_low_by_a_hit_is_checked_again_next_turn():
    # switched in at 65% against a 34% max hit (65 - 34 = 31 >= 30: accepted); hit to 31%, the next hit can KO it
    g = Sim([mon(1, level=14, hp=6, mx=30), mon(2, level=12, hp=65, mx=100)])
    g.enemy, g.foe_hits, g.bench_hits = mon(900, level=4, species=2), 34.0, {2: 34.0}
    real = g.battle_turn

    def bt(a):
        r = real(a)
        if "switch" in a:
            g.party[0].hp = 31                                 # the switch-in takes the 34% hit
        return r
    g.battle_turn = bt
    out = g._grind_battle(15, {"steps": 0})
    assert ("battle_turn", {"switch": 1}) in g.calls and "move" not in g.names()
    assert out[:2] == ("interrupted", "low_hp") and g.names()[-1] == "run"


def test_method_3_reads_the_lead_fresh_each_battle_so_pp_spent_stops_it():
    # the strong lead's PP runs out in the first battle: the next pre-battle check must see it, not a snapshot
    weak, strong = mon(1, level=5, exp=125), mon(2, level=14, exp=2744, nick="Bowline")
    g = Sim([weak, strong], share=SHARE_OFF, gain=10)
    win = g.battle_turn

    def battle_turn(action):
        r = win(action)
        if r.get("reason") == "battle_won":
            next(m for m in g.party if m.personality == 2).pp = [40, 0, 0, 0]
        return r
    g.battle_turn = battle_turn
    r = g.grind(target_level=7, cap=20)
    assert (r["status"], r["reason"]) == ("interrupted", "no_pp") and r["battles"] == 1 and "Bowline" in r["hint"]


def test_ninjask_and_shedinja_share_a_personality_and_are_told_apart_by_species():
    from pipeline.rom.evo_methods import EVO_LEVEL_SHEDINJA
    sp = {"290": {"growth_rate": "erratic", "evolutions": [{"method": EVO_LEVEL_SHEDINJA, "target": 292}]},
          "291": {"growth_rate": "medium_fast", "exp_yield": 64}, "292": {"growth_rate": "medium_fast", "exp_yield": 64},
          "2": {"growth_rate": "medium_fast", "exp_yield": 64}}
    g = Sim([mon(7, level=9, species=291, nick="Gale"), mon(7, level=6, species=292, nick="Husk")], species=sp, gain=60)
    r = g.grind(target_level=7, cap=15)
    assert r["reason"] == "target_reached" and [(m["name"], m["slot"]) for m in r["members"]] == [("Husk", 2)]
    assert ("party_order", 1, 2) in g.calls and [m.species for m in g.party] == [291, 292]   # Husk led, order put back


# -- owner's ruling (after D-166 item 97): a member at the cap goes in the PC before the battles --------------------

def test_a_member_at_the_cap_stops_grind_before_the_battles_naming_it():
    # tides-04: Bowline at the cap with the share on would soak exp and end grind early: stop, nothing pressed
    capped = mon(3, level=20, exp=8000, nick="Bowline")
    whirl, barn = mon(1, level=9, exp=729, nick="Whirlpool"), mon(2, level=6, exp=216, nick="Barnacle")
    g = Sim([whirl, barn, capped], share=dict(SHARE_OFF, on=True), bag={"Rare Candy": 1})
    r = g.grind(target_level=10, cap=20)
    assert (r["status"], r["reason"]) == ("interrupted", "capped_in_party") and r["capped"] == ["Bowline"]
    assert g.names() == ["use_item"] and r["battles"] == 0 and r["items_used"] == {"Rare Candy": 1}   # candies still run
    h = r["hint"]
    assert 'pc_deposit("Bowline"' in h and 'pc_withdraw' in h and "keep_capped=True" in h and "slot" not in h


def test_the_capped_hint_names_the_nearest_pc():
    g = Sim([mon(1, level=5, exp=125), mon(2, level=10, exp=1320, nick="Bowline")], share=None)
    g._nav = lambda: NS(places=[{"kind": "pc", "map": "2.2", "town": "Oldale Town"}, {"kind": "pc", "map": "3.1", "town": "Dewford Town"}])
    g._routes = lambda keys, s: [{"map": "3.1", "steps": 90}, {"map": "2.2", "steps": 40}]
    st = g._state
    g._state = lambda: NS(**{**vars(st()), "map_group": 0, "map_num": 9})
    assert "Oldale Town's Pokémon Center (40 steps)" in g.grind(target_level=6, cap=10)["hint"]


def test_a_capped_member_that_would_not_gain_does_not_stop_grind():
    # nobody else under the cap to lead: method 4 with the share off, the capped one only a safety switch-in
    weak, strong = mon(1, level=5, exp=125), mon(2, level=10, exp=1320)
    r = Sim([strong, weak], share=dict(SHARE_OFF, on=True)).grind(target_level=6, cap=10)
    assert r["reason"] == "target_reached"
    # no Exp. Share in the ROM: it gains only if it fights
    g = Sim([mon(2, level=10, exp=1320), mon(1, level=5, exp=125), mon(3, level=7, exp=343)],
            share={"have": False, "on": None, "kind": "none"})
    assert g.grind(target_level=8, cap=10)["reason"] != "capped_in_party"


def test_an_unknown_exp_share_counts_as_on_for_a_capped_member():
    g = Sim([mon(1, level=5, exp=125), mon(2, level=10, exp=1320, nick="Bowline")], share=None)
    r = g.grind(target_level=6, cap=10)
    assert r["reason"] == "capped_in_party" and "find_encounter" not in g.names()


def test_a_held_exp_share_stops_only_when_the_capped_member_holds_it():
    capped = mon(2, level=10, exp=1320, nick="Bowline")
    capped.held_item = 461
    g = Sim([mon(1, level=5, exp=125), capped], share={"have": True, "on": None, "kind": "held", "source": "t"})
    g.profile.mechanics = {"exp_share": {"kind": "held", "item": 461}}
    r = g.grind(target_level=6, cap=10)
    assert r["reason"] == "capped_in_party" and "take_item" in r["hint"]
    capped.held_item = 0
    assert g.grind(target_level=6, cap=10)["reason"] != "capped_in_party"


def test_every_living_member_at_the_cap_is_target_reached():
    g = Sim([mon(1, level=10, exp=1000), mon(2, level=10, exp=1320)], share=dict(SHARE_OFF, on=True))
    r = g.grind(cap=10)
    assert (r["status"], r["reason"]) == ("done", "target_reached") and g.calls == []
