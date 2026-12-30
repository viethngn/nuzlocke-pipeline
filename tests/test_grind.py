"""grind against a scripted battle game: the player's lead and move, the cap, and every hand-back (D-175)."""
import json
from copy import deepcopy
from fractions import Fraction
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.grind import GrindMixin, exp_bonus, exp_estimate, exp_gen, exp_species
from pipeline.paths import rom_dir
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
PSN, BRN, SLP2 = 1 << 3, 1 << 4, 2
LUCKY = {470: {"id": 470, "name": "Lucky Egg", "pocket": "Items", "hold_effect_name": "LUCKY_EGG", "hold_param": 0, "effect": {}}}


class Sim(GrindMixin):
    """find_encounter starts a battle; two moves win it; a win gives every member `gain` exp (medium fast levels), only
    the lead while the Exp. Share is off. The preview: `theirs` (default one foe hit of `foe_hits` maxPct), `mine_extra`."""

    def __init__(self, party, gain=100, foe_level=3, trainer_hint=False, species=SPECIES, bag=None, share=None):
        self.party, self.gain, self.foe_level, self.trainer_hint = party, gain, foe_level, trainer_hint
        self._species_cache, self.profile, self.client, self.bag = species, NS(rom_id="t"), None, dict(bag or {})
        self.calls, self.enemy, self.hits = [], None, 0
        self.foe_hits, self.theirs, self.mine_extra, self.pv_extra, self.shiny, self.pp_used = 10.0, None, {}, {}, False, 0
        self.status_after_win = None           # (personality, status1) set when a battle is won
        if share is not None:
            self.share = dict(share)
            self.exp_share = lambda: dict(self.share)
            self.set_exp_share = lambda on: self.calls.append(("set_exp_share", on))

    def _item_table(self):
        return ITEMS

    def _bag_qty(self, rec):
        return self.bag.get(rec["name"], 0)

    def lead(self):
        return next(m for m in self.party if not m.is_egg)

    def battle_preview(self):
        self.calls.append(("battle_preview",))
        lead = self.lead()
        return {"mine": [{"move": self.MOVES[m], "pp": pp, "maxPct": 50.0, **self.mine_extra.get(self.MOVES[m], {})} for m, pp in zip(lead.moves, lead.pp) if m],
                "theirs": self.theirs or [{"move": "Tackle", "maxPct": self.foe_hits, "critMaxPct": self.foe_hits * 1.5}], **self.pv_extra}

    def _state(self):
        # fresh objects on every read, as the real state reader builds them: identity (`is`) never matches across reads
        return NS(mode="battle" if self.enemy else "overworld", party=deepcopy(self.party), enemy_party=[self.enemy] if self.enemy else None,
                  battle_format=getattr(self, "fmt", None), summary=lambda: {"mode": "battle" if self.enemy else "overworld"})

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
        self.enemy.shiny = self.shiny
        return {"status": "done", "reason": "battle", "steps": 5}

    def battle_turn(self, action):
        self.calls.append(("battle_turn", dict(action)))
        turn = {"status": "done", "reason": "turn", "steps": 1}
        if action.get("advance"):
            return turn | ({"hint": "Trainer Joey would like to battle!"} if self.trainer_hint else {})
        assert "move" in action, action         # grind never switches, runs or uses an item
        self.hits += 1
        self.lead().pp[action["move"]] -= self.pp_used
        if self.hits < 2:
            return turn
        self.enemy = None
        share_off = getattr(self, "share", None) and self.share["on"] is False
        for m in self.party:
            if not m.is_egg and (not share_off or m is self.lead()):
                m.exp += self.gain
                while m.exp >= (m.level + 1) ** 3:
                    m.level += 1
            if self.status_after_win and m.personality == self.status_after_win[0]:
                m.status = self.status_after_win[1]
        return {"status": "done", "reason": "battle_won", "steps": 2}

    def names(self):
        return [c[0] if c[0] != "battle_turn" else next(iter(c[1])) for c in self.calls]

    def actions(self):
        return [c[1] for c in self.calls if c[0] == "battle_turn"]


def test_fights_with_the_lead_and_only_the_chosen_move_up_to_the_target():
    g = Sim([mon(1, level=9, exp=729)])
    r = g.grind(move="Scratch", target_level=10, cap=15)
    assert (r["status"], r["reason"], r["battles"]) == ("done", "target_reached", 3)
    assert {a["move"] for a in g.actions() if "move" in a} == {1}            # Scratch, though Ember hits harder
    assert all(c[2] == "grind" for c in g.calls if c[0] == "find_encounter")
    assert r["lead"] == {"name": "M1", "before": 9, "after": 10, "gained_exp": 300, "exp_per_battle": 100.0}
    assert r["grind_event"] == {"type": "grind_session", "battles": 3, "target": 10, "cap": 15, "lead": "M1",
                                "levels_before": [9], "levels_after": [10], "stopped": "done/target_reached"}
    assert not {"members", "items_used", "item_events", "switches", "restored", "capped", "levels"} & set(r)


def test_the_target_is_clamped_to_the_cap_and_max_battles_gives_the_pace():
    assert Sim([mon(1, level=9, exp=729)], gain=2000).grind(move=2, target_level=50, cap=10)["target"] == 10
    r = Sim([mon(1, level=9, exp=729)], gain=10).grind(move=2, target_level=12, cap=15, max_battles=2)
    assert (r["reason"], r["battles"], r["lead"]["battles_to_target"]) == ("max_battles", 2, 98)


def test_grind_never_reorders_and_never_switches():
    egg = mon(3, level=1, nick="EGG")
    egg.is_egg = True
    g = Sim([egg, mon(1, level=9, exp=729, hp=20), mon(2, level=20, exp=8000)], share={"have": True, "on": True, "kind": "party"})
    r = g.grind(move=2, max_battles=3, cap=30)
    assert r["lead"]["name"] == "M1" and r["battles"] == 3 and r["exp_share"] == {"have": True, "on": True, "kind": "party"}
    assert set(g.names()) == {"find_encounter", "advance", "battle_preview", "move"}     # no party_order, set_exp_share


def test_a_foe_hit_that_can_ko_the_lead_hands_back_the_open_battle():
    # item 271: the foe's Water Gun at its upper bound can KO a lead at 68/92; items 234, 251: an unknown damage
    g = Sim([mon(1, hp=68, mx=92), mon(2)])
    g.theirs = [{"move": "Tackle", "maxPct": 20.0, "critMaxPct": 30.0},
                {"move": "Water Gun", "maxPct": 60.0, "critMaxPct": 70.0, "could_be_up_to": 80.0}]
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "danger", 0)
    assert "Water Gun" in r["hint"] and "Tackle" not in r["hint"] and r["preview"]["theirs"] == g.theirs
    assert g.actions() == [{"advance": True}] and g.enemy is not None
    g = Sim([mon(1)])
    g.theirs = [{"move": "Magnitude", "damage": "unknown"}]
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "danger" and "Magnitude" in r["hint"]


def test_cap_pass_hands_back_without_running():
    # the foe (yield 64, Lv. 20) would give far more than the 71 exp that remain to Lv. 10
    g = Sim([mon(1, level=9, exp=900)], foe_level=20)
    r = g.grind(move=2, target_level=12, cap=10)
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "cap_limit", 0) and "preview" in r
    assert g.actions() == [{"advance": True}] and g.party[0].level == 9
    g = Sim([mon(1, level=9, exp=900)], species={})
    assert g.grind(move=2, cap=15, target_level=12)["reason"] == "cap_unknown" and "move" not in g.names()


def test_the_cap_covers_the_party_unless_the_exp_share_is_known_off():
    def run(share):
        g = Sim([mon(1, level=5, exp=125), mon(2, level=10, exp=1300, nick="Near")], foe_level=6, share=share)
        return g.grind(move=2, target_level=6, cap=10)
    r = run(None)                                                       # unread: the bench gains through it
    assert r["reason"] == "cap_limit" and "Near" in r["hint"]
    assert run({"have": True, "on": True, "kind": "party"})["reason"] == "cap_limit"
    assert run({"have": True, "on": False, "kind": "party"})["reason"] == "target_reached"


def test_grind_stops_before_a_lucky_egg_ko_passes_the_cap():
    def run(held):
        g = Sim([mon(1, level=9, exp=750)], gain=300, foe_level=20, species={"1": {**SPECIES["1"], "evolutions": []}, "2": SPECIES["2"]})
        g._item_table = lambda: {**ITEMS, **LUCKY}
        g.profile = NS(rom_id="t", layout="expansion", mechanics={"gen": 9})
        g.party[0].held_item, g.party[0].ot_id, g.party[0].friendship = held, 7, 70
        read = g._state
        g._state = lambda: NS(**{**vars(read()), "player_id": 7})
        return g.grind(move=2, target_level=10, cap=10)
    assert run(0)["reason"] == "target_reached"          # 750 + 536 at most: Lv 10, not over the cap
    assert (run(470)["reason"], run(470)["battles"]) == ("cap_limit", 0)       # with the egg up to 804: Lv 11


def test_recoil_poison_and_confusion_count_with_the_foe_hit():
    # lead at 8/40, the foe's max hit 15% (6 HP): alone it leaves 2 HP, with our recoil (5% = 2 HP) it kills
    g = Sim([mon(1, hp=8, mx=40)])
    g.foe_hits, g.mine_extra = 15.0, {"Ember": {"self_damage_pct": 5.0}}
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "danger" and "Tackle" in r["hint"] and g.actions() == [{"advance": True}]
    g = Sim([mon(1, hp=8, mx=40)])                                  # poisoned in this battle: 5 HP at the end of the turn
    g.foe_hits, g.pv_extra = 10.0, {"end_of_turn": {"you": {"hp_after": 3, "max_hp": 40}}, "status": {"you": "PSN"}}
    assert g.grind(move=2, cap=15)["reason"] == "danger" and "move" not in g.names()
    g = Sim([mon(1, hp=8, mx=40)])                                  # confused: a self-hit of up to 15%
    g.foe_hits, g.pv_extra = 10.0, {"confusion_self_hit": {"chance": 0.33, "maxPct": 15.0}}
    assert g.grind(move=2, cap=15)["reason"] == "danger"
    g = Sim([mon(1, hp=8, mx=40)])                                  # Sturdy-like 1 HP left, then a poison tick
    g.theirs = [{"move": "Rock Slide", "maxPct": 90.0, "critMaxPct": 99.0, "survives_at_1": "Focus Sash"}]
    g.pv_extra = {"end_of_turn": {"you": {"hp_after": 6, "max_hp": 40}}}
    assert g.grind(move=2, cap=15)["reason"] == "danger"
    g = Sim([mon(1, hp=8, mx=40)])
    g.foe_hits = 10.0                                               # 4 HP and nothing else: it attacks
    assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached"


def test_an_unknown_own_row_is_danger():
    # lead at 8/40, our move's row is unknown: so is its recoil, the foe's 4 to 6 HP may not be all it loses
    for row in ({"error": "calc failed"}, {"damage": "unknown"}, {"maxPct": None}):
        g = Sim([mon(1, hp=8, mx=40)])
        g.foe_hits, g.mine_extra = 10.0, {"Ember": row}
        assert g.grind(move=2, cap=15)["reason"] == "danger" and "move" not in g.names(), row
    g = Sim([mon(1, hp=8, mx=40)])
    g.foe_hits, g.mine_extra = 10.0, {"Ember": {"maxPct": 50.0}}                     # known and no recoil: it attacks
    assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached"


def test_a_perish_count_or_a_foe_destiny_bond_hands_back():
    for side, vol, reason in (("you", {"perish": 3}, "perish_count"), ("foe", {"destiny_bond": True}, "destiny_bond")):
        g = Sim([mon(1)])
        g.pv_extra = {"conditions": {side: {"volatiles": vol}, "turn": 2}}
        r = g.grind(move=2, cap=15)
        assert r["reason"] == reason and "move" not in g.names() and "preview" in r


def test_danger_is_judged_at_the_live_battle_hp():
    g = Sim([mon(1, hp=30, mx=40)])                                 # the party copy says 30; the battle says 8
    g.foe_hits, g.pv_extra = 18.0, {"hp": {"you": "8/40", "foe": "20/20"}}
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "danger" and "8/40" in r["hint"] and "move" not in g.names()


def test_a_shiny_foe_is_handed_back_before_any_move():
    g = Sim([mon(1)])
    g.shiny = True
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "shiny") and "preview" in r and g.actions() == [{"advance": True}]


def test_a_wild_double_battle_is_named_and_handed_back_before_any_move():
    g = Sim([mon(1)])
    g.fmt = "double"
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "double_battle") and "double" in r["hint"]
    assert "preview" in r and g.actions() == [{"advance": True}]


def test_a_foe_immune_to_the_move_hands_back():
    g = Sim([mon(1)])
    g.mine_extra = {"Ember": {"maxPct": 0, "no_effect": "type immunity: Fire does not affect Flash Fire"}}
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "no_effect" and "Flash Fire" in r["hint"] and "move" not in g.names()


def test_pp_is_read_live_before_every_press_and_never_reaches_struggle():
    g = Sim([mon(1, level=9, exp=729, pp=(40, 0, 1))])              # Ember's last PP; Scratch is empty too, Growl is a status move
    g.pp_used = 1                                                   # the battle spends the last PP on the first hit
    r = g.grind(move=2, target_level=12, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "no_pp") and g.names().count("move") == 1 and g.enemy is not None and "yours" in r["hint"]
    assert "Ember has no PP left (grind never uses another move or Struggle)" in r["hint"] and "move_fallback" not in r


def test_mid_battle_pp_running_out_hands_back_the_open_battle_even_with_another_damaging_move():   # D-292 (c)
    g = Sim([mon(1, level=9, exp=729, pp=(40, 35, 1), nick="Argo")])     # Scratch still has 35 PP
    g.pp_used = 1                                                   # Ember's last PP goes on the first hit
    r = g.grind(move="Ember", target_level=12, cap=15, max_battles=1)
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "no_pp", 0)
    assert [a["move"] for a in g.actions() if "move" in a] == [2]             # Ember once, never Scratch, never Struggle
    assert g.enemy is not None and "preview" in r and "yours" in r["hint"] and "move_fallback" not in r
    assert "Argo's Ember has no PP left" in r["hint"]


def test_no_fallback_note_while_the_chosen_move_has_pp():
    r = Sim([mon(1, level=9, exp=729)]).grind(move=2, target_level=12, cap=15, max_battles=1)
    assert r["reason"] == "max_battles" and "move_fallback" not in r


def test_the_fallback_helper_is_gone():                              # D-292: grind has no other-move path
    assert not hasattr(GrindMixin, "_fallback")


def test_between_battles_a_chosen_move_without_pp_stops_even_when_another_damaging_move_has_some():   # D-292 (a)
    r = (g := Sim([mon(1, level=9, exp=729, pp=(40, 35, 0))])).grind(move=2, target_level=12, cap=15, max_battles=1)
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "no_pp", 0)
    assert g.calls == [] and "move_fallback" not in r                # nothing pressed, no search


def test_pp_running_out_on_the_last_hit_stops_before_the_next_search():   # D-292 (b)
    g = Sim([mon(1, level=9, exp=729, pp=(40, 35, 2))])
    g.pp_used = 1                                                   # two hits win the battle and spend Ember's last 2 PP
    r = g.grind(move=2, target_level=15, cap=15, max_battles=5)
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "no_pp", 1)
    assert g.names().count("find_encounter") == 1 and g.enemy is None
    assert [a["move"] for a in g.actions() if "move" in a] == [2, 2]
    assert "heal at a Pokémon Center" in r["hint"] and "yours" not in r["hint"]


PP_ITEMS = {**ITEMS, 34: {"id": 34, "name": "Ether", "effect": {"pp": 10}, "hold_param": 0},
            35: {"id": 35, "name": "Max Ether", "effect": {"pp": "full"}, "hold_param": 0},
            139: {"id": 139, "name": "Leppa Berry", "effect": {"pp": 10}, "hold_param": 0}}


def test_the_no_pp_hint_names_pp_items_only_from_the_bag():
    def hint(bag, table=lambda: PP_ITEMS):
        g = Sim([mon(1, pp=(40, 35, 0), nick="Argo")], bag=bag)
        g._item_table = table
        r = g.grind(move=2, cap=15)
        assert (r["reason"], g.calls) == ("no_pp", [])
        return r["hint"]
    h = hint({})
    assert h == "Argo's Ember has no PP left: heal at a Pokémon Center, then call grind again"
    h = hint({"Ether": 2, "Leppa Berry": 1, "Max Ether": 0})
    assert h == ("Argo's Ember has no PP left: heal at a Pokémon Center or use_item(\"Ether\", slot=\"Argo\", move=2) / "
                 "use_item(\"Leppa Berry\", slot=\"Argo\", move=2), then call grind again")      # move= is Ember's 0-based slot
    assert "Max Ether" not in h
    assert "Ether" not in hint({"Antidote": 3})                     # a non-PP item is never named
    def boom():
        raise RuntimeError("bag unread")
    assert hint({"Ether": 2}, boom) == "Argo's Ember has no PP left: heal at a Pokémon Center, then call grind again"


def test_mid_battle_danger_is_checked_before_no_pp():               # both at once: danger wins, nothing pressed
    g = Sim([mon(1, level=9, exp=729, pp=(40, 35, 1))])
    g.pp_used = 1
    real = g.battle_preview
    g.battle_preview = lambda: (g.__setattr__("foe_hits", 200.0) if g.hits else None) or real()   # lethal from turn 2
    r = g.grind(move=2, target_level=12, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "danger") and [a["move"] for a in g.actions() if "move" in a] == [2]


def test_an_endless_step_budget_stops_after_three():
    g = Sim([mon(1)])
    g.find_encounter = lambda *a, **k: g.calls.append(("find_encounter",)) or {"status": "done", "reason": "step_budget", "steps": 200}
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"], r["steps"]) == ("interrupted", "step_budget", 600) and len(g.calls) == 3


def test_a_blocked_or_failing_move_hands_back():
    for extra in ({"blocked": "Disabled"}, {"fails": "the foe is not asleep"}):
        g = Sim([mon(1)])
        g.mine_extra = {"Ember": extra}
        r = g.grind(move="Ember", cap=15)
        assert r["reason"] == "move_blocked" and list(extra.values())[0] in r["hint"] and "move" not in g.names()


def test_bad_move_presses_nothing():
    g = Sim([mon(1)])
    for move in ("Growl", "Surf", 3, 7, True):                  # a status move, not known, an empty slot, no slot
        assert g.grind(move=move)["reason"] == "bad_move"
    assert g.grind(move=2, max_battles=0)["reason"] == "bad_max_battles" and g.calls == []


def test_no_pp_in_any_damaging_move_stops_before_walking():
    r = (g := Sim([mon(1, pp=(40, 0, 0), nick="Bowline")])).grind(move=2, cap=15)     # Growl (status) still has PP
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "no_pp", 0) and g.calls == []
    assert "Bowline's Ember has no PP left: heal at a Pokémon Center" in r["hint"]


def test_unreadable_pp_in_the_other_damaging_move_counts_as_none_between_battles():
    g = Sim([mon(1, pp=(40, None, 0))])
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "no_pp") and g.calls == []


def test_another_moves_danger_or_immunity_never_matters_and_the_empty_move_is_never_pressed():
    for extra in ({"self_damage_pct": 100}, {"no_effect": "type immunity: Normal does not affect Ghost"}, {"blocked": "Disabled"}):
        g = Sim([mon(1, pp=(40, 35, 0))])
        g.mine_extra = {"Scratch": extra}
        r = g.grind(move=2, cap=15)
        assert r["reason"] == "no_pp" and g.calls == []
    g = Sim([mon(1, pp=(40, 35, 1))])                               # an unaffected other move: grind still uses only Ember
    g.mine_extra = {"Scratch": {"no_effect": "immune"}}
    assert g.grind(move=2, cap=15, max_battles=1)["reason"] == "max_battles" and {a["move"] for a in g.actions() if "move" in a} == {2}


def test_a_won_battle_that_ends_on_a_learn_prompt_counts():   # item 251
    g = Sim([mon(1, level=9, exp=729)])
    real = g.battle_turn
    g.battle_turn = lambda a: (r := real(a))["reason"] != "battle_won" and r or {
        "status": "interrupted", "reason": "choice_prompt", "steps": 1, "new_events": [{"type": "battle_end", "outcome": "won"}], "prompt": "learn"}
    r = g.grind(move=2, target_level=12, cap=15)
    assert (r["status"], r["reason"], r["battles"], r["prompt"]) == ("interrupted", "choice_prompt", 1, "learn")
    assert not any(set(a) & {"answer", "forget"} for a in g.actions())


class Logged(Sim):
    """Sim whose calls hand back log events as the real tools do: a turn's hits, a KO and the battle's end; in battle
    ``faint_in`` the foe's first hit faints the lead (interrupted/choose_switch with the faint)."""
    faint_in, no = None, 0

    def find_encounter(self, method, max_steps=200, purpose=None, **kw):
        self.no += 1
        return super().find_encounter(method, max_steps, purpose, **kw) | {"new_events": [{"type": "walked", "battle": self.no}]}

    def battle_turn(self, action):
        if "move" in action and self.no == self.faint_in:
            self.calls.append(("battle_turn", dict(action)))
            self.lead().hp = 0
            hit = {"move": "Tackle", "side": "foe", "target": self.lead().nickname, "damage": 30, "hp_after": 0}
            return {"status": "interrupted", "reason": "choose_switch", "steps": 1, "new_events": [
                {"type": "hits", "hits": [hit]}, {"type": "faint", "personality": self.lead().personality, "hit": hit,
                                                  "target": {"personality": self.lead().personality, "species_id": 280},
                                                  "attacker": {"personality": 900}, "turn": 1}]}
        r = super().battle_turn(action)
        if "move" not in action:
            return r
        ev = [{"type": "hits", "battle": self.no, "hits": [{"turn": self.hits, "battle": self.no}]}]
        return r | {"new_events": ev + ([{"type": "ko", "battle": self.no}, {"type": "battle_end", "outcome": "won", "battle": self.no}]
                                        if r["reason"] == "battle_won" else [])}


def test_every_battles_events_are_handed_back_in_order_the_stopping_one_too():   # audit r5 #7, item 301
    g = Logged([mon(1, level=9, exp=729), mon(2)])
    g.faint_in = 3
    r = g.grind(move=2, target_level=15, cap=15)
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "choose_switch", 2)
    assert [(e["type"], e.get("battle")) for e in r["new_events"]] == [
        *[x for b in (1, 2) for x in (("walked", b), ("hits", b), ("hits", b), ("ko", b), ("battle_end", b))],
        ("walked", 3), ("hits", None), ("faint", None)]
    assert r["new_events"][-1]["hit"]["hp_after"] == 0
    done = Logged([mon(1, level=9, exp=729)]).grind(move=2, target_level=15, cap=15, max_battles=1)
    assert done["reason"] == "max_battles" and [e["type"] for e in done["new_events"]][-1] == "battle_end"


def test_a_bridge_error_keeps_the_events_of_the_battles_already_played():
    from pipeline.emu.client import BridgeTimeout
    g = Logged([mon(1, level=9, exp=729), mon(2)])
    real = g.find_encounter

    def find(*a, **kw):
        if g.no == 2:
            raise BridgeTimeout("no answer")
        return real(*a, **kw)
    g.find_encounter = find
    r = g.grind(move=2, target_level=15, cap=15)
    assert r["error"] == "no answer" and "status" not in r
    assert [(e["type"], e["battle"]) for e in r["new_events"] if e["type"] == "battle_end"] == [("battle_end", 1), ("battle_end", 2)]


def test_a_death_inside_a_grind_reaches_the_log_with_its_faint(tmp_path):   # Review Focus 3; tides-04 e009231
    from tests.test_run_recorder import _with_engine, events
    from tests.test_run_recorder import mon as rmon, st as rst
    g = Logged([mon(1, level=9, exp=729), mon(2)])
    g.faint_in = 3
    rec, d = _live_log(tmp_path, g)
    rec.around("grind", {"move": 2}, lambda: g.grind(move=2, target_level=15, cap=15))
    ev = events(d)
    ends = [e for e in ev if e["type"] == "battle_end"]
    assert [e["data"]["outcome"] for e in ends] == ["won", "won"]
    faint = next(e for e in ev if e["type"] == "faint")
    assert faint["data"]["hit"]["move"] == "Tackle" and faint["data"]["personality"] == 1
    death = next(e for e in ev if e["type"] == "death")
    assert death["data"]["personality"] == 1 and death["data"]["cause_event"] == faint["id"]
    # the third battle is still open: its battle_end comes from the call that ends it
    rec.around("battle_turn", {"action": {"run": True}}, lambda: {"status": "done", "reason": "ran", "new_events": [
        {"type": "battle_end", "outcome": "ran"}]})
    ev = events(d)
    assert [e["data"]["outcome"] for e in ev if e["type"] == "battle_end"] == ["won", "won", "ran"]
    opens = [e["type"] for e in ev if e["type"] in ("battle_start", "battle_end")]
    assert opens == ["battle_start", "battle_end"] * 3     # one start per battle, never a second for an open one


def test_a_battle_that_never_ends_hands_back_at_the_turn_limit():
    g = Sim([mon(1)])
    g.battle_turn = lambda a: g.calls.append(("battle_turn", a)) or {"status": "done", "reason": "turn", "steps": 1}
    r = g.grind(move=2, cap=15)
    assert (r["reason"], r["turns"], r["battles"]) == ("turn_limit", 30, 0) and "preview" in r


def test_a_trainer_battle_stops_the_grind():
    g = Sim([mon(1)], trainer_hint=True)
    r = g.grind(move=2, target_level=12, cap=15)
    assert (r["status"], r["reason"]) == ("interrupted", "trainer_battle") and "move" not in g.names() and "preview" in r


def test_a_find_encounter_stop_is_returned_and_step_budget_walks_on():
    g = Sim([mon(1)])
    stops = [{"status": "done", "reason": "step_budget", "steps": 200}, {"status": "interrupted", "reason": "trainer_ahead", "steps": 3}]
    g.find_encounter = lambda *a, **k: stops.pop(0)
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"], r["find_encounter"], r["steps"]) == ("interrupted", "trainer_ahead", "trainer_ahead", 203)


def test_a_fainted_member_or_an_unreadable_slot_stops_grind_before_walking():
    g = Sim([mon(1), mon(2, hp=0, nick="Gone")])
    r = g.grind(move=2, target_level=12, cap=15)
    assert (r["status"], r["reason"], r["steps"]) == ("interrupted", "fainted_member", 0) and "Gone" in r["hint"] and "bury" in r["hint"]
    g = Sim([mon(1), {"bad_checksum": True}])
    assert g.grind(move=2, target_level=12, cap=15)["reason"] == "party_unreadable" and g.calls == []
    egg = mon(3, hp=0, mx=0)
    egg.is_egg = True                                                       # an Egg at 0 HP is not fainted
    assert Sim([mon(1, level=9, exp=729), egg]).grind(move=2, target_level=10, cap=15)["reason"] == "target_reached"


def test_a_leads_starting_status_always_stops_but_a_non_leads_trains_on():   # note 340
    for status, word in ((PSN, "poisoned"), (SLP2, "asleep")):
        g = Sim([mon(1, status=status, nick="Bowline")])
        r = g.grind(move=2, target_level=12, cap=15)
        assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "status", 0) and g.calls == []
        assert f"Bowline is {word}" in r["hint"] and "Center" in r["hint"]
    g = Sim([mon(1, level=9, exp=729), mon(2, status=PSN)])
    assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached"


def test_a_status_gained_during_the_call_stops_after_that_battle_with_the_facts():
    g = Sim([mon(1, level=9, exp=729), mon(2, nick="Bowline", ability="Guts")], gain=10, bag={"Full Heal": 1})
    g.status_after_win = (2, BRN)
    r = g.grind(move=2, target_level=12, cap=15)
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "status", 1)
    assert "Bowline is burned" in r["hint"] and "Guts: Attack x1.5" in r["hint"] and "Full Heal" in r["hint"]


def _engine_check(eng, g):
    """grind's check as the MCP wrapper builds it: the engine judging the Sim's current party."""
    return lambda tool, a: eng.check(tool, a, st(map_=(0, 16), party=g.party))


def test_a_dead_by_the_rules_member_at_full_hp_stops_grind_before_any_press(env):
    # tides-04: a nurse revived a dead Wingull to full HP; grind must not battle with it in the party
    eng = make_engine(env)
    eng.ledger.areas_used["route-101"] = "e000001"
    eng.ledger.dead[2] = "e000009"
    g = Sim([mon(1, level=9, exp=729), mon(2, level=12, nick="Wingull")])
    r = g.grind(move=2, target_level=10, cap=15, check=_engine_check(eng, g))
    assert (r["status"], r["reason"]) == ("interrupted", "fainted_member") and g.calls == [] and r["steps"] == 0
    assert "Wingull (slot 1)" in r["hint"] and "bury it (slot 1), then call grind again" in r["hint"]
    g.party.pop()                                                            # buried: grind runs
    assert g.grind(move=2, target_level=10, cap=15, check=_engine_check(eng, g))["reason"] == "target_reached"


def test_the_engine_is_asked_again_before_every_battle(env):
    eng = make_engine(env)
    eng.ledger.areas_used["route-101"] = "e000001"
    g = Sim([mon(1, level=9, exp=729), mon(2, level=9, exp=729, nick="Wingull")], gain=10)
    real = _engine_check(eng, g)

    def check(tool, a):
        if g.names().count("find_encounter") == 1:
            eng.ledger.dead[2] = "e000009"                                 # dead by the rules, HP still read above 0
        return real(tool, a)
    r = g.grind(move=2, target_level=12, cap=15, check=check)
    assert r["reason"] == "fainted_member" and r["battles"] == 1 and "Wingull (slot 1)" in r["hint"]


def test_the_move_slot_may_be_text():
    g = Sim([mon(1, level=9, exp=729)])
    assert g.grind(move="1", target_level=10, cap=15)["reason"] == "target_reached"
    assert {a["move"] for a in g.actions() if "move" in a} == {1}


@pytest.mark.parametrize("move", ["0", "4", "99", "-1", "1.5", "", "\u00b2", "\uff11"])
def test_a_bad_move_slot_as_text_is_refused_before_any_battle(move):
    g = Sim([mon(1, level=9, exp=729)])                    # slot 0 holds no damaging move
    assert g.grind(move=move, target_level=10, cap=15)["reason"] == "bad_move" and g.calls == []


def test_battles_on_an_unused_area_are_refused_before_any_press(env):
    g = Sim([mon(1)])
    r = g.grind(move=2, target_level=12, cap=15, check=_engine_check(make_engine(env), g))
    assert (r["status"], r["reason"]) == ("failed", "rule_blocked") and "still unused" in r["hint"] and g.calls == []


def test_the_danger_hint_names_only_what_the_preview_carries():
    # live (Mirage Tower, Route 112): "with Thunder Shock's recoil" for a move whose row has no self-damage key
    g = Sim([mon(1, hp=13, mx=19)])
    g.theirs = [{"move": "Double Slap", "maxPct": 210.5, "critMaxPct": 300.0}, {"move": "Pound", "maxPct": 10.0, "critMaxPct": 15.0}]
    h = g.grind(move=2, cap=15)["hint"]
    assert "Double Slap can KO M1 at 13/19 HP" in h and "Pound" not in h
    assert not any(w in h for w in ("recoil", "self-damage", "confusion", "end-of-turn")), h
    g = Sim([mon(1, hp=8, mx=40)])                                   # the row's own self-damage: named with its why
    g.foe_hits, g.mine_extra = 15.0, {"Ember": {"self_damage_pct": 5.0, "self_damage_why": "recoil up to 2 HP"}}
    h = g.grind(move=2, cap=15)["hint"]
    assert "Ember's self-damage (recoil up to 2 HP)" in h and "confusion" not in h and "end-of-turn" not in h
    g = Sim([mon(1, hp=8, mx=40)])                                   # poison alone kills: no foe hit needed
    g.foe_hits, g.pv_extra = 1.0, {"end_of_turn": {"you": {"hp_after": 0, "max_hp": 40}}}
    h = g.grind(move=2, cap=15)["hint"]
    assert "the end-of-turn damage (8 HP) alone can KO M1" in h and "recoil" not in h
    g = Sim([mon(1, hp=8, mx=40)])                                   # an unknown foe row is unknown, not "can KO"
    g.theirs = [{"move": "Magnitude", "damage": "unknown"}]
    h = g.grind(move=2, cap=15)["hint"]
    assert "cannot tell the damage of the foe's Magnitude" in h and "can KO" not in h


def test_the_danger_hint_joins_losses_that_cannot_both_happen_with_or():
    # a confused lead that hits itself does not move: its recoil and the self-hit are one or the other
    g = Sim([mon(1, hp=8, mx=40)])
    g.foe_hits = 15.0
    g.mine_extra = {"Ember": {"self_damage_pct": 10.0, "self_damage_why": "recoil up to 4 HP"}}
    g.pv_extra = {"confusion_self_hit": {"chance": 0.33, "maxPct": 10.0}, "end_of_turn": {"you": {"hp_after": 7, "max_hp": 40}}}
    h = g.grind(move=2, cap=15)["hint"]
    assert "Ember's self-damage (recoil up to 4 HP) or a confusion self-hit (up to 10.0%) and the end-of-turn damage (1 HP)" in h, h
    g = Sim([mon(1, hp=4, mx=40)])                                  # alone: the same joining
    g.foe_hits = 1.0
    g.mine_extra = {"Ember": {"self_damage_pct": 10.0, "self_damage_why": "recoil up to 4 HP"}}
    g.pv_extra = {"confusion_self_hit": {"chance": 0.33, "maxPct": 10.0}}
    h = g.grind(move=2, cap=15)["hint"]
    assert "(recoil up to 4 HP) or a confusion self-hit (up to 10.0%) alone can KO M1" in h, h


def test_the_danger_hint_says_a_missing_row_plainly():
    g = Sim([mon(1, hp=8, mx=40)])
    real = g.battle_preview
    g.battle_preview = lambda: {**(pv := real()), "mine": [r for r in pv["mine"] if r["move"] != "Ember"]}
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "danger" and r["hint"].startswith("the preview has no row for Ember")
    from pipeline.exec.grind import danger_hint
    h = danger_hint({"mine": [], "theirs": [{"move": "Tackle", "maxPct": 10.0, "critMaxPct": 15.0}]},
                    NS(nickname="M1", hp=8, max_hp=40), "Ember")
    assert h.startswith("the preview has no row for Ember") and "cannot tell the preview" not in h, h


def test_bad_move_lists_only_damaging_moves_from_slot_0():
    h = Sim([mon(1)]).grind(move="Growl")["hint"]
    assert "(1: Scratch, 2: Ember)" in h and "Growl" not in h
    assert "no damaging move" in Sim([mon(1, moves=(45,), pp=(40,))]).grind(move=0)["hint"]


def test_a_lead_at_or_over_the_cap_says_so_and_plays_nothing():
    # live: Mightyena Lv 25, cap 24 -> done/target_reached, 0 battles, nothing about the cap
    g = Sim([mon(1, level=25, exp=25 ** 3, nick="Mightyena")])
    r = g.grind(move=2, cap=24)
    assert (r["status"], r["reason"], r["battles"]) == ("failed", "at_cap", 0) and g.calls == []
    assert "Lv. 25" in r["hint"] and "cap 24" in r["hint"] and "no battle" in r["hint"]
    r = Sim([mon(1, level=12, exp=12 ** 3)]).grind(move=2, target_level=10, cap=24)   # under the cap, over the target
    assert (r["status"], r["reason"]) == ("done", "target_reached") and "no battle was played" in r["hint"]
    r = Sim([mon(1, level=30, exp=30 ** 3)]).grind(move=2, target_level=20)            # caps off (cap None): no cap named
    assert r["reason"] == "target_reached" and "cap" not in r["hint"]


def test_no_encounter_tiles_never_points_to_an_unused_area():
    g = Sim([mon(1)])
    g.find_encounter = lambda *a, **k: {"status": "failed", "reason": "no_encounter_tiles", "steps": 0,
                                        "hint": 'no tall grass on this map; travel_to("Route 112") there, then call find_encounter '
                                                "again; Route 112's encounter is still unused"}
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"], r["find_encounter"]) == ("failed", "no_encounter_tiles", "no_encounter_tiles")
    assert "Route 112" not in r["hint"] and "find_encounter" not in r["hint"] and "used area" in r["hint"]
    assert "no method or with (land)" in r["hint"]          # areas_used may hold rod or surf keys (separate_fishing_surf)


def test_exp_estimate_takes_the_larger_formula():
    assert exp_estimate(64, 3, 9) >= 64 * 3 // 7
    assert exp_estimate(64, 20, 9) > exp_estimate(64, 3, 9)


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


def test_heart_and_soul_gains_never_pass_the_estimate():
    """Read from the logs of nuzmode-test-4 and gods-of-war-01 (exp setting x1): (yield, foe level, trainer, sent in
    alone or by the Exp. Share, gain); a setting of x2 doubles the gain."""
    p = json.loads((rom_dir("pokemon-hns-79ee6df0") / "profile.json").read_text())
    cap, gen = p["mechanics"]["exp_cap"], exp_gen(p)
    for yield_, foe, trainer, shared, got in [
            (52, 2, False, False, 14), (64, 5, True, False, 67), (65, 20, False, False, 123), (65, 20, False, True, 51),
            (172, 21, False, True, 144)]:
        top = exp_estimate(yield_, foe, 11, gen=gen, shared=shared, bonus=Fraction(3, 2) if trainer else 1, cap=16, exp_cap=cap)
        assert 2 * got <= top <= 4 * got, (yield_, foe, top)
    assert exp_estimate(65, 20, 11, gen=gen, exp_cap={**cap, "setting_max": 1}) == 65 * 20 // 7


def test_a_fractional_exp_setting_is_rounded_up_never_cut():
    assert [exp_estimate(65, 20, 11, gen=4, exp_cap={"setting_max": x}) for x in (1, 1.5, 2)] == [185, 278, 370]


def test_the_exp_setting_read_now_replaces_the_highest_one():
    """A Lv 30 foe of yield 184 in a trainer battle, by Heart & Soul's rules: 184 * 30 // 7 * 1.5 = 1182 at x1."""
    p = json.loads((rom_dir("pokemon-hns-79ee6df0") / "profile.json").read_text())
    est = lambda y, lv, b=1, **k: exp_estimate(y, lv, 30, gen=exp_gen(p), bonus=b, cap=33, exp_cap=p["mechanics"]["exp_cap"], **k)  # noqa: E731
    assert [est(184, 30, Fraction(3, 2), setting=x) for x in (None, 0, 1, 1.5, 2)] == [2364, 0, 1182, 1773, 2364]
    assert est(184, 30, Fraction(3, 2)) == 2364
    assert est(65, 20, setting=1.5) == 278                  # 277.5
    assert exp_estimate(65, 20, 11, gen=4) == 185           # a ROM with no exp setting


@pytest.mark.parametrize("setting, over", [(None, True), (2, True), (1.5, False), (1, False), (0, False)])
def test_grinds_cap_stop_follows_the_exp_setting_of_the_state(setting, over):
    """341 exp short of Lv 11 (cap 10); the foe (yield 64, Lv 20) gives 182 at x1, 273 at x1.5 and 364 at x2."""
    lead = mon(1, level=9, exp=11 ** 3 - 341)
    lead.held_item, lead.ot_id, lead.friendship = 0, 7, 70
    g = Sim([lead], gain=1, foe_level=20)
    g.profile = NS(rom_id="t", mechanics={"exp_gen": 4, "exp_cap": {"below_cap_boost": False, "setting_max": 2}})
    read = g._state
    g._state = lambda: NS(**{**vars(read()), "player_id": 7, "exp_setting": setting})
    assert (g.grind(move=2, target_level=10, cap=10, max_battles=1)["reason"] == "cap_limit") is over


DITTO, GOLEM, PIDGEY = 132, 76, 16


def _battler(species, pers, ability="Sturdy", moves=(33,), transformed=False):
    return NS(species_id=species, personality=pers, ability=ability, moves=[{"id": m} for m in moves],
              volatile={"transformed": transformed})


class CopyTables:
    def move(self, i): return NS(effect_name="EFFECT_TRANSFORM" if i == 144 else "EFFECT_HIT")
    def species(self, i): return NS(abilities=[7, 0] if i == DITTO else [1, 0])
    def ability(self, i): return NS(name={7: "Imposter"}.get(i, "Keen Eye"))


@pytest.mark.parametrize("moves, battlers, want", [
    ((144,), [_battler(GOLEM, 1), _battler(DITTO, 9, "Limber", (144,))], {DITTO, GOLEM}),
    ((33,), [_battler(GOLEM, 1), _battler(DITTO, 9, "Imposter")], {DITTO, GOLEM}),
    ((144,), [_battler(PIDGEY, 1), _battler(GOLEM, 9, transformed=True)], {GOLEM}),       # copied before our switch
    ((144,), [_battler(GOLEM, 1), _battler(PIDGEY, 8), None, _battler(DITTO, 9, "Limber", (144,))], {DITTO, GOLEM, PIDGEY}),
    ((144,), [], {DITTO, GOLEM}), ((33,), [], {DITTO, GOLEM})],
    ids=["transform", "imposter", "transformed", "double", "unread", "unread-imposter"])
def test_a_foe_that_copies_can_pay_as_what_it_copied(moves, battlers, want):
    ditto = NS(species=DITTO, personality=9, moves=list(moves))
    assert exp_species(ditto, battlers, CopyTables(), [NS(species=GOLEM)]) == want
    pidgey = NS(species=PIDGEY, personality=8, moves=[33])
    assert exp_species(pidgey, [_battler(GOLEM, 1), _battler(PIDGEY, 8, "Keen Eye")], CopyTables(), []) == {PIDGEY}


def test_grinds_cap_stop_counts_a_transformed_ditto_as_what_it_copied(monkeypatch):
    """Lv 10 Ditto as our Golem (yield 248), Heart & Soul's formula at setting x2: 708 exp, not Ditto's 288."""
    import pipeline.exec.grind as grind_mod
    g = GrindMixin()
    g.client, g.battle = None, NS(tables=CopyTables())
    g.profile = NS(mechanics={"exp_gen": 4, "exp_cap": {"below_cap_boost": False, "setting_max": 2}})
    g._species = lambda: {str(GOLEM): {"exp_yield": 248, "growth_rate": "medium_fast"}, str(DITTO): {"exp_yield": 101},
                          str(PIDGEY): {"exp_yield": 50}}
    g._item_table, g._read_bag = lambda: {"1": {}}, lambda: {}
    lead = NS(species=GOLEM, personality=1, level=16, exp=17 ** 3 - 500, nickname="Atlas", held_item=0, ot_id=7, friendship=70)
    for on, over in (([_battler(GOLEM, 1), _battler(GOLEM, 9, transformed=True)], True), ([], True),
                     ([_battler(PIDGEY, 1), _battler(DITTO, 9, "Limber")], False)):
        monkeypatch.setattr(grind_mod, "read_battlers", lambda *a, on=on: on)
        assert g._would_pass([lead], NS(species=DITTO, personality=9, level=10, moves=[33]), 16, player_id=7)[0] is over


def test_exp_gen_is_the_mechanics_gen_unless_the_profile_names_another():
    assert [exp_gen(p) for p in ({"mechanics": {"gen": 9}}, {"mechanics": {"gen": 9, "exp_gen": 4}}, {"layout": "vanilla"},
                                 {"layout": "expansion"})] == [9, 4, 3, None]


def test_exp_estimate_matches_every_logged_catch():
    """A catch gives exp as a KO does (gen 9): the 9 catches of tides-03/04, gains from the battle text, levels from
    the battle_start events. tides-03 e000328: Tide Lv 6 caught Spearow Lv 3, gained 21 and grew to Lv 7."""
    sea = {"kind": "soft", "at_cap_divisor": 2, "proven_caps": [15], "below_cap_boost": False}
    for yield_, foe, me, got in [(56, 2, 6, 12), (52, 3, 6, 21), (64, 4, 7, 35), (56, 2, 7, 11), (54, 2, 7, 10),
                                 (60, 4, 11, 22), (59, 5, 9, 38), (57, 6, 10, 45), (55, 6, 10, 44)]:
        assert exp_estimate(yield_, foe, me, gen=9, cap=15, exp_cap=sea) == got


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


def _live_log(tmp_path, g):
    """A recorder with rules whose state reads follow the scripted game ``g`` (each battle's foe its own Pokémon)."""
    from tests.test_run_recorder import _with_engine
    from tests.test_run_recorder import mon as rmon, st as rst
    rec, d = _with_engine(tmp_path, [rst()])
    rec._reader = lambda c, p: rst("battle" if g.enemy else "overworld", map_=(0, 16),
                                   party=[rmon(m.personality, hp=m.hp) for m in g.party],
                                   enemy=[NS(**vars(rmon(900 + g.no, 261, level=3)), shiny=False)] if g.enemy else None)
    rec._screen = lambda c, p: NS(is_trainer=False, text="", mode="battle" if g.enemy else "overworld")
    return rec, d


def test_each_grind_battle_is_logged_whole_before_the_next_one_begins(tmp_path):    # task 30 fault 1
    from tests.test_run_recorder import events
    g = Logged([mon(1, level=9, exp=729), mon(2)])
    rec, d = _live_log(tmp_path, g)
    rec.around("grind", {"move": 2}, lambda: g.grind(move=2, target_level=15, cap=15, max_battles=3))
    ev = events(d)
    starts = [i for i, e in enumerate(ev) if e["type"] == "battle_start"]
    ends = [i for i, e in enumerate(ev) if e["type"] == "battle_end"]
    assert len(starts) == len(ends) == 3 and all(s < e for s, e in zip(starts, ends)) and ends[0] < starts[1] < ends[1] < starts[2]
    for b, (s, e) in enumerate(zip(starts, ends), 1):
        inside = ev[s:(starts + [len(ev)])[b]]          # up to the next battle's start
        assert ev[s]["data"]["opponent"][0]["personality"] == 900 + b and ev[s]["data"]["party"]   # its own foe, our party
        hits = [h["battle"] for x in inside if x["type"] == "turn" for h in x["data"]["hits"]]
        assert hits == [b, b], (b, hits)                                    # both of its hits, the KO one too
        assert [x["type"] for x in inside if x["type"] in ("encounter", "ko", "encounter_end")] == ["encounter", "ko", "encounter_end"]
    assert ev[-1]["type"] == "goal_end" and ev[-2]["type"] == "grind_session"


def test_a_server_death_inside_a_grind_keeps_the_battles_already_played(tmp_path):    # task 30 fault 2
    """Killed while the third battle is being found: the log already holds the first two whole, and a fold of it equals
    the live ledger; killed inside the third battle: the actor reads it open and incomplete, as any open battle."""
    import shutil
    from pipeline.nuzlocke.engine import RulesEngine
    from pipeline.nuzlocke.rules import load_rules
    from pipeline.run.recorder import open_battle_log
    from tests.test_run_recorder import events
    g = Logged([mon(1, level=9, exp=729), mon(2)])
    rec, d = _live_log(tmp_path, g)
    snaps, find, turn = {}, g.find_encounter, g.battle_turn

    def snap(name):         # the log as a process killed now leaves it
        shutil.copytree(d, tmp_path / name)
        snaps[name] = deepcopy(vars(rec.engine.ledger))

    def found(*a, **kw):
        if g.no == 2:
            snap("between")
        return find(*a, **kw)

    def played(action):
        if g.no == 3 and "move" in action:
            snap("inside")
        return turn(action)
    g.find_encounter, g.battle_turn = found, played
    rec.around("grind", {"move": 2}, lambda: g.grind(move=2, target_level=15, cap=15, max_battles=3))
    between = events(tmp_path / "between")
    assert [e["type"] for e in between].count("battle_end") == 2 and between[-1]["type"] != "goal_end"
    assert [e["type"] for e in between].count("encounter_end") == 2
    ext = tmp_path / "ext"
    for name in ("between", "inside"):
        refold = vars(RulesEngine(tmp_path / name, load_rules(tmp_path / name), ext).ledger)
        live = snaps[name]
        # the tail holds event copies (the log's add ts and frame); area_of_map is the engine's bound lookup
        assert {k for k in live if live[k] != refold.get(k)} <= {"tail", "area_of_map"}, name
    assert open_battle_log(events(tmp_path / "between")) is None
    restarted = events(tmp_path / "inside") + [{"id": "e999999", "type": "goal_start", "data": {"tool": "battle_turn"}}]
    ob = open_battle_log(restarted)
    assert ob is not None and ob["complete"] is False


# -- mid-battle hand-backs: Bide, status, trap, move lock, stat drops (notes 340, 351, 353) ------------------------------

def staged(g, *turns):
    """Each preview adds turns[i] (i = the hits so far; the last one repeats)."""
    g.battle_preview = lambda: {**Sim.battle_preview(g), **turns[min(g.hits, len(turns) - 1)]}
    return g


def bide(foe_hp=None):
    return {"conditions": {"foe": {"volatiles": {"bide": True}}}, **({"hp": {"you": "30/30", "foe": foe_hp}} if foe_hp else {})}


BIDE_ROW = [{"move": "Tackle", "maxPct": 10.0, "critMaxPct": 15.0}, {"move": "Bide", "maxPct": 200.0, "critMaxPct": 200.0}]


def test_bide_that_stores_nothing_never_stops_and_its_row_is_not_danger():
    for turns in (({},), (bide("20/20"),), ({"hp": {"you": "30/30", "foe": "20/20"}}, bide("20/20"))):
        g = staged(Sim([mon(1, level=9, exp=729)]), *turns)
        g.theirs = BIDE_ROW
        assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached", turns


class Long(Sim):
    """Sim whose battles take ``length`` moves to win."""
    length = 2

    def battle_turn(self, action):
        if "move" in action and self.hits + 1 < self.length:
            self.calls.append(("battle_turn", dict(action)))
            self.hits += 1
            return {"status": "done", "reason": "turn", "steps": 1}
        return super().battle_turn(action)


def foe_at(hp):
    return {"hp": {"you": "30/30", "foe": hp}}


def test_bide_storing_damage_hands_back_with_what_it_took():
    # the hits of the turn Bide first shows are not stored: the baseline is the HP read then, not the turn before (65c788de)
    g = staged(Long([mon(1, level=9, exp=729)]), foe_at("20/20"), bide("14/20"), bide("14/20"))
    g.length = 3
    assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached"
    g = staged(Sim([mon(1)]), bide("20/20"), bide("14/20"))     # seen at 20, then 14: 6 HP stored
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "bide_stored", 0)
    assert "6 HP" in r["hint"] and "M1" in r["hint"] and g.names().count("move") == 1 and g.enemy is not None
    g = staged(Sim([mon(1)]), bide())                           # its HP unread: never guessed safe
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "bide_stored" and "an unread amount" in r["hint"] and "move" not in g.names()
    g = staged(Sim([mon(1)]), bide("20/20"), bide())            # seen at a known HP, then unread
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "bide_stored" and "an unread amount" in r["hint"] and g.names().count("move") == 1


def test_bide_that_ends_and_starts_again_takes_a_fresh_baseline():
    g = staged(Long([mon(1)]), bide("20/20"), foe_at("12/20"), bide("12/20"), bide("9/20"))
    g.length = 5
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "bide_stored" and "3 HP" in r["hint"] and g.names().count("move") == 3


def test_danger_takes_the_lower_of_party_and_battle_hp_and_the_party_hp_when_the_battle_is_unread():
    g = Sim([mon(1, hp=8, mx=40)])                                  # the party says 8; the battle says 30
    g.foe_hits, g.pv_extra = 18.0, {"hp": {"you": "30/40", "foe": "20/20"}}
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "danger" and "8/40" in r["hint"] and "move" not in g.names()
    for unread in ({"hp": {"foe": "20/20"}}, {"hp": {"you": "?/40", "foe": "20/20"}}, {}):
        g = Sim([mon(1, hp=8, mx=40)])
        g.foe_hits, g.pv_extra = 18.0, unread
        r = g.grind(move=2, cap=15)
        assert r["reason"] == "danger" and "8/40" in r["hint"], unread
        g = Sim([mon(1, level=9, exp=729, hp=30, mx=40)])          # party HP safe, battle unread: it attacks
        g.foe_hits, g.pv_extra = 18.0, unread
        assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached", unread


def test_a_lock_on_the_lead_hands_back_the_open_battle():
    for lock, says in (({"by": "Encore", "forced": "Ember", "turns": 2}, "M1 is locked into Ember by Encore"),
                       ({"by": "Outrage", "forced": None}, "M1 is locked into one move by Outrage"),
                       ({"by": "recharging", "skips_turn": True}, "M1 is recharging: no move this turn"),
                       ({"blocked": {"Growl": "Taunt"}, "turns": {"taunt": 2}}, "M1 cannot use Growl (Taunt)")):
        g = staged(Sim([mon(1)]), {"lock": lock})
        r = g.grind(move=2, cap=15)
        assert (r["status"], r["reason"]) == ("interrupted", "move_locked") and says in r["hint"], lock
        assert "move" not in g.names() and r["preview"]["lock"] == lock


def test_a_bad_status_on_the_lead_in_battle_hands_back_but_confusion_does_not():
    for shown, word in (("PAR", "paralyzed"), ("SLP 2 turns", "asleep"), ("TOX 3", "badly poisoned"), ("BRN", "burned")):
        g = staged(Sim([mon(1)]), {}, {"status": {"you": shown}})
        r = g.grind(move=2, cap=15)
        assert (r["status"], r["reason"]) == ("interrupted", "status") and f"M1 is {word}" in r["hint"], shown
        assert g.names().count("move") == 1 and g.enemy is not None
    g = staged(Sim([mon(1, level=9, exp=729)]), {"status": {"you": "confused"}, "conditions": {"you": {"volatiles": {"confusion": 2}}}})
    assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached"


def test_a_stage_at_minus_four_hands_back_minus_three_does_not():
    g = staged(Sim([mon(1)]), {"boosts": {"you": {"atk": -4, "spe": -1}}})
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "stat_drop" and "Attack -4" in r["hint"] and "Speed" not in r["hint"] and "move" not in g.names()
    g = staged(Sim([mon(1, level=9, exp=729)]), {"boosts": {"you": {"atk": -3, "acc": -3}, "foe": {"def": -6}}})
    assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached"


def test_a_blocked_run_hands_back_but_the_first_battle_sure_or_unknown_run_does_not():
    blocked = {"chance": 0.0, "next_chance": 0.0, "blocked": "the foe's Shadow Tag"}
    g = staged(Sim([mon(1)]), {"run": blocked})
    r = g.grind(move=2, cap=15)
    assert r["reason"] == "trapped" and "M1 cannot escape: the foe's Shadow Tag" in r["hint"] and "move" not in g.names()
    for run in ({"chance": 0.0, "blocked": "the game's first battle: no running"}, {"chance": 1.0, "sure": "Run Away"},
                {"chance": None, "unknown": "the foe's ability is unread"}):
        g = staged(Sim([mon(1, level=9, exp=729)]), {"run": run})
        assert g.grind(move=2, target_level=10, cap=15)["reason"] == "target_reached", run


def test_danger_wins_over_every_new_hand_back_on_the_same_turn():
    g = staged(Sim([mon(1, hp=8, mx=40)]), {"status": {"you": "PAR"}, "run": {"blocked": "you are trapped by Mean Look"},
                                            "lock": {"by": "Encore", "forced": "Ember"}, "boosts": {"you": {"atk": -6}}})
    g.foe_hits = 30.0
    assert g.grind(move=2, cap=15)["reason"] == "danger"


def test_an_evolution_after_a_win_names_the_prompt_and_counts_the_battle():   # note 353
    for extra, says in (({"mon": "M1", "to": "Ivysaur"}, "M1 is evolving into Ivysaur"), ({}, "a party Pokémon is evolving")):
        g = Sim([mon(1, level=9, exp=729)])
        real = g.battle_turn
        g.battle_turn = lambda a, real=real, extra=extra: (r := real(a))["reason"] != "battle_won" and r or {
            "status": "interrupted", "reason": "evolution", "steps": 1, "new_events": [{"type": "battle_end", "outcome": "won"}], **extra}
        r = g.grind(move=2, target_level=12, cap=15)
        assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "evolution", 1)
        assert says in r["hint"] and 'battle_turn({"evolution": "allow"})' in r["hint"] and '{"evolution": "cancel"}' in r["hint"]
        assert {x: r[x] for x in extra} == extra


def test_a_trainer_battle_with_the_other_intro_wording_stops_the_grind():
    for hint, stops in (("You are challenged by Lass Ann!", True), ("You are challenged by Lass Ann and Sailor Ned!", True),
                        ("You encountered a wild Kelpie!", False)):
        g = Sim([mon(1)])
        turn = g.battle_turn
        g.battle_turn = lambda a, turn=turn, hint=hint: turn(a) | ({"hint": hint} if a.get("advance") else {})
        r = g.grind(move=2, target_level=12, cap=15)
        assert (r["reason"] == "trainer_battle") is stops, (hint, r)
        assert ("move" in g.names()) is not stops


class OwnMode(Logged):
    """A game with its own Nuzlocke mode: ``falls`` faints in battle ``falls_in``, which is won, and leaves the party."""
    falls, falls_in = None, 1

    def battle_turn(self, action):
        r = super().battle_turn(action)
        if r["reason"] == "battle_won" and self.no == self.falls_in:
            self.party = [m for m in self.party if m.personality != self.falls]
        return r


def test_a_member_the_game_boxed_after_a_battle_stops_grind():
    for falls_in, max_battles in ((1, 5), (2, 5), (2, 2)):                  # also when the budget ends with it
        g = OwnMode([mon(1, level=9, exp=729), mon(2, nick="Gone"), mon(3)], gain=10)
        g.falls, g.falls_in = 2, falls_in
        r = g.grind(move=2, target_level=12, cap=15, max_battles=max_battles)
        assert (r["status"], r["reason"], r["battles"]) == ("interrupted", "fainted_member", falls_in)
        assert "Gone" in r["hint"] and "nothing to bury" in r["hint"]
        assert g.names().count("find_encounter") == falls_in
        assert [e["type"] for e in r["new_events"]].count("battle_end") == falls_in


def test_the_lead_the_game_boxed_stops_grind_and_its_move_slot_is_never_used_by_the_next():
    g = OwnMode([mon(1, level=9, exp=729, nick="Lead"), mon(2, level=9, exp=729, moves=(10, 52, 10))], gain=10)
    g.falls = 1
    r = g.grind(move=2, target_level=12, cap=15)
    assert (r["status"], r["reason"], r["battles"], r["lead"]["name"]) == ("interrupted", "fainted_member", 1, "Lead")
    assert "Lead left the party" in r["hint"] and g.names().count("find_encounter") == 1
    assert sum("move" in a for a in g.actions()) == 2 and g.party[0].pp == [40, 35, 25, 0]
    # the target already reached by the new lead is no "done" either
    g = OwnMode([mon(1, level=9, exp=729), mon(2, level=30)], gain=10)
    g.falls = 1
    assert g.grind(move=2, target_level=12, cap=40)["reason"] == "fainted_member"


def test_a_repel_that_blocks_every_wild_pokemon_ends_grind_with_find_encounters_words():
    g = Sim([mon(1)])
    g.find_encounter = lambda *a, **k: {"status": "failed", "reason": "repel_blocks", "steps": 0,
                                        "hint": "a repel is active for 50 more steps"}
    r = g.grind(move=2, cap=15)
    assert (r["status"], r["reason"], r["find_encounter"], r["battles"]) == ("failed", "repel_blocks", "repel_blocks", 0)
    assert r["hint"] == "a repel is active for 50 more steps" and "battle_turn" not in g.names()


def test_a_future_sight_that_lands_this_turn_counts_as_a_loss():
    from pipeline.exec.grind import danger_hint, one_shot
    m = mon(1, hp=20, mx=40)
    late = lambda **kw: {"theirs": [{"move": "Tackle", "maxPct": 20.0, "critMaxPct": 30.0}], "mine": [],  # noqa: E731
                         "delayed_hit": {"move": "Future Sight", "turns": 1, **kw}}
    assert not one_shot(late(maxPct=10.0, critMaxPct=15.0), m)                   # 12 + 6 of 20
    both = late(maxPct=15.0, critMaxPct=20.0)                                     # 12 + 8
    assert one_shot(both, m) and "Tackle can KO M1" in danger_hint(both, m, None)
    assert "with the foe's Future Sight that lands this turn" in danger_hint(both, m, None)
    alone = late(maxPct=50.0)
    assert one_shot(alone, m) and "the foe's Future Sight that lands this turn alone can KO M1" in danger_hint(alone, m, None)
    dark = late(damage="unknown", why="x")
    assert one_shot(dark, m) and "cannot tell the damage of the foe's Future Sight" in danger_hint(dark, m, None)
    assert not one_shot(late(damage="unknown", turns=2), m) and not one_shot(late(maxPct=90.0, turns=2), m)
