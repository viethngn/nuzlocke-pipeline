import copy
import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.field import FieldMixin
from pipeline.state.reader import REPEL_STEPS_VAR, VARS_START, GameState, Obj
from pipeline.world import behaviors as B
from pipeline.world.mapdata import MapData, ObjectEvent
from pipeline.world.world import World
from tests.test_travel import _door_sim

W, H = 8, 6
GW = W + 15


def make_world(behaviours=None, cells=None):
    grid = [0] * (GW * (H + 14))
    behs = {0: 0}
    for (x, y), v in (behaviours or {}).items():
        grid[(y + 7) * GW + x + 7] = behs.setdefault(v, len(behs))
    for (x, y), (coll, elev) in (cells or {}).items():
        i = (y + 7) * GW + x + 7
        grid[i] = (grid[i] & 0x3FF) | (coll << 10) | (elev << 12)
    table = bytearray(1024)
    for v, mt in behs.items():
        table[mt * 2] = v
    return World(0, 0, W, H, grid, MapData(0, W, H, bytes(table), bytes(1024)), set())


def mon(hp, max_hp=20, species=280):
    return NS(species=species, nickname="N", hp=hp, max_hp=max_hp, level=5, status=0)


CENTER = "0.5"
PLACES = [{"kind": "pokemon_center", "map": CENTER, "town": "Town", "object": {"x": 3, "y": 2, "local_id": 1}}]


class Sim(FieldMixin):
    client = profile = rom = None
    _not_walkable, _locked, _learn_prompt_open = Executor._not_walkable, Executor._locked, Executor._learn_prompt_open

    def __init__(self, world, pos=(0, 0), key="0.0", objects=(), party=None, surfing=False):
        g, n = key.split(".")
        self.s = GameState(frame=0, mode="overworld", map_group=int(g), map_num=int(n), x=pos[0], y=pos[1],
                           objects=list(objects), party=party if party is not None else [mon(5)])
        self.world = world
        self.surfing = surfing
        self.walks, self.interacts, self.chooses, self.travels, self.advances = [], [], [], [], 0
        self.detour_limits = []
        self.confirms = []
        self.walk_confirms = []
        self.battle_after = None      # battle on the n-th walk
        self.dialog = ("", False)
        self.after_choose = lambda: None
        self.saves, self.save_result = 0, {"status": "done", "reason": "saved", "saved": True}

    def save_game(self):
        self.saves += 1
        if isinstance(self.save_result, Exception):
            raise self.save_result
        return self.save_result

    def _state(self):
        return copy.deepcopy(self.s)

    @property
    def world_cache(self):
        return NS(get=lambda c, p, r, s: self.world)

    def _is_surfing(self, state):
        return self.surfing

    def _nav(self):
        return NS(places=PLACES)

    def walk_to(self, x, y, *, avoid_grass=True, max_steps=200, swim=False, fight_trainers=False, confirm=False,
                detour_limit=1.5):
        self.walks.append((x, y, avoid_grass, swim))
        self.walk_confirms.append(confirm)
        self.detour_limits.append(detour_limit)
        if self.battle_after is not None and len(self.walks) >= self.battle_after:
            self.s.mode = "battle"
            return {"status": "interrupted", "reason": "battle", "steps": 1}
        self.s.x, self.s.y = x, y
        return {"status": "done", "reason": "reached", "steps": 3}

    def travel_to(self, target, fight_trainers=False, confirm=False, detour_limit=1.5):
        self.travels.append(target)
        self.confirms.append(confirm)
        self.s.map_group, self.s.map_num, self.s.x, self.s.y = 0, 5, 3, 5
        return {"status": "done", "reason": "reached", "steps": 7, "legs": []}

    def interact(self, direction=None):
        self.interacts.append(direction)
        text, prompt = self.dialog
        self.s.mode = "dialogue"
        self.s.text, self.s.prompt_open = text, prompt
        return {"status": "interrupted" if prompt else "done", "reason": "choice_prompt" if prompt else "closed",
                "steps": 2, "hint": text}

    def choose(self, option):
        self.chooses.append(option)
        self.s.mode, self.s.text, self.s.prompt_open = "overworld", "", False
        self.after_choose()
        return {"status": "done", "reason": "closed", "steps": 2, "hint": "We hope to see you again!"}

    def advance_dialog(self):
        self.advances += 1
        self.s.mode = "overworld"
        return {"status": "done", "reason": "closed", "steps": 1}


GRASS = {(3, 3): B.MB_TALL_GRASS, (4, 3): B.MB_TALL_GRASS, (6, 5): B.MB_TALL_GRASS}


def test_land_paces_between_grass_tiles_until_battle():
    sim = Sim(make_world(GRASS))
    sim.battle_after = 4
    r = sim.find_encounter("land")
    assert r["status"] == "done" and r["reason"] == "battle"
    assert [(w[0], w[1]) for w in sim.walks] == [(3, 3), (4, 3), (3, 3), (4, 3)]
    assert all(not w[2] and not w[3] for w in sim.walks)       # grass is wanted; not swimming
    assert sim.walk_confirms == [True] * 4                      # find_encounter's own check stands for the pacing


def test_land_cave_tiles_count():
    sim = Sim(make_world({(2, 2): B.MB_CAVE, (3, 2): B.MB_CAVE}))
    sim.battle_after = 1
    assert sim.find_encounter("land")["reason"] == "battle"


def test_land_without_encounter_tiles_fails():
    r = Sim(make_world()).find_encounter("land")
    assert r["status"] == "failed" and r["reason"] == "no_encounter_tiles"


TOWN = {"id": "town", "name": "Town", "maps": ["0.0", "0.7"], "by_map": {"0.0": {"land": {"slots": []}}}}


def _building_sim(routes, check=None):
    """Inside a house (map 0.7, no grass) of Town, whose outdoor map 0.0 has land encounters."""
    sim = Sim(make_world(), key="0.7")
    sim._nav = lambda: NS(places=PLACES, areas={"town": TOWN}, map_names={"0.0": "TOWN"},
                          resolve=lambda t: {"maps": {"0.0"}} if t == "Town" else {"error": "unknown"})
    sim.route_calls = []

    def routes_fn(keys, s, limit=4):
        sim.route_calls.append(sorted(keys))
        return routes
    sim._routes = routes_fn
    if check is not None:
        sim.encounter_check = check
    return sim


def test_no_encounter_tiles_in_a_building_names_the_towns_grass_and_travel_to():
    seen = []

    def check(state, confirm):
        seen.append((f"{state.map_group}.{state.map_num}", confirm))
        return "Town's encounter is still unused: a wild battle in this grass will count as its one chance"
    sim = _building_sim([{"map": "0.0", "steps": 6, "trainers_on_path": []}], check)
    r = sim.find_encounter("land")
    assert r["status"] == "failed" and r["reason"] == "no_encounter_tiles"
    assert sim.route_calls == [["0.0"]] and sim.walks == [] and sim.travels == []
    assert 'travel_to("Town")' in r["hint"] and "Town" in r["hint"] and "6 steps" in r["hint"]
    assert "still unused" in r["hint"]
    assert seen == [("0.0", True)] and (sim.s.map_group, sim.s.map_num) == (0, 7)   # the player's state untouched


def test_no_encounter_tiles_used_area_leaves_out_the_unused_clause():
    sim = _building_sim([{"map": "0.0", "steps": 6, "trainers_on_path": []}], lambda state, confirm: None)
    r = sim.find_encounter("land")
    assert 'travel_to("Town")' in r["hint"] and "unused" not in r["hint"]


def test_no_encounter_tiles_without_a_reachable_encounter_map_keeps_the_hint():
    r = _building_sim([]).find_encounter("land")          # the graph finds no way to one
    assert r["status"] == "failed" and r["reason"] == "no_encounter_tiles"
    assert r["hint"] == "this map has no land encounter table in the area data: no wild battle starts here that way"
    r = Sim(make_world()).find_encounter("land")          # no world graph at all
    assert r["hint"] == "no land encounter tiles on this map (by the hand list of tile behaviours)"


def _graph_sim(edges, flags=b""):
    """GRASS world whose grass (region 1) is cut off from the player's region 0 in the world graph."""
    sim = Sim(make_world(GRASS))
    sim.s.flags = flags
    label = {(x, y): 1 if (x, y) in GRASS else 0 for y in range(H) for x in range(W)}
    sim._regions = lambda key: (label, lambda i: f"{key}:{i}")
    out = {}
    for e in edges:
        out.setdefault(e["from"], []).append(e)
    sim._nav = lambda: NS(places=PLACES, out=out)
    return sim


def test_land_grass_behind_a_gate_fails_before_walking():
    # Littleroot (map 0.9): the grass patch is walled off by a Cut tree; nothing must be pressed
    cut = {"from": "0.0:0", "to": "0.0:1", "kind": "gate", "gate": "cut", "at": [2, 3], "map": "0.0"}
    sim = _graph_sim([cut])
    r = sim.find_encounter("land")
    assert r["status"] == "failed" and r["reason"] == "no_reachable_encounter_tiles"
    assert sim.walks == [] and r["steps"] == 0
    assert "(3, 3)" in r["hint"] and "cut at (2, 3)" in r["hint"]


@pytest.mark.parametrize("gate", ["flag_clear:9", "item_ball:9"])
def test_land_grass_behind_a_cleared_flag_is_reachable(gate):
    flag = {"from": "0.0:0", "to": "0.0:1", "kind": "gate", "gate": gate, "at": [2, 3], "map": "0.0"}
    sim = _graph_sim([flag], flags=bytes([0, 2]))      # flag 9 set: the blocker (or the picked-up ball) is gone
    sim.battle_after = 1
    assert sim.find_encounter("land")["reason"] == "battle"
    sim = _graph_sim([flag], flags=bytes([0, 0]))
    assert sim.find_encounter("land")["reason"] == "no_reachable_encounter_tiles"


def test_step_budget_interrupts():
    sim = Sim(make_world(GRASS))
    r = sim.find_encounter("land", max_steps=7)
    assert r["status"] == "interrupted" and r["reason"] == "step_budget" and r["steps"] >= 7


def test_rod_methods_delegate_to_fish_with_max_casts():
    sim = Sim(make_world(GRASS))
    calls = []

    def fish(m):
        calls.append(m)
        return {"status": "done", "reason": "no_bite", "method": "old_rod"}
    sim.fish = fish
    r = sim.find_encounter("old_rod", max_casts=3)
    assert calls == ["old_rod"] * 3 and r["reason"] == "max_casts" and r["casts"] == 3 and not sim.walks


def test_water_refused_when_not_surfing():
    water = {(3, 3): B.MB_OCEAN_WATER, (4, 3): B.MB_OCEAN_WATER}
    sim = Sim(make_world(water), surfing=False)
    r = sim.find_encounter("water")
    assert r["status"] == "failed" and r["reason"] == "not_surfing" and not sim.walks


def test_water_needs_the_discovered_flag():
    sim = Sim(make_world(), surfing=None)
    r = sim.find_encounter("water")
    assert r["reason"] == "not_discovered" and "gPlayerAvatar" in r["hint"]


def test_water_swims_while_surfing():
    water = {(3, 3): B.MB_OCEAN_WATER, (4, 3): B.MB_OCEAN_WATER}
    sim = Sim(make_world(water), pos=(3, 3), surfing=True)
    sim.battle_after = 2
    r = sim.find_encounter("water")
    assert r["reason"] == "battle" and sim.walks[0][3] is True


def test_not_in_overworld_and_bad_method():
    sim = Sim(make_world(GRASS))
    assert sim.find_encounter("lava")["reason"] == "bad_method"
    sim.s.mode, sim.s.text = "dialogue", "DAD: So, did it work out?"
    r = sim.find_encounter("land")
    assert r["reason"] == "not_in_overworld" and sim.walks == []
    assert r["hint"] == ("a message is open ('DAD: So, did it work out?'): advance_dialog, or "
                         "choose at a question; nothing pressed")                    # task-24 live, fault 19: it was empty


# -- heal_at_center: nurse at (3, 2) behind a counter at (3, 3); the player stands at (3, 4)
CENTER_WORLD = {(3, 3): B.MB_COUNTER}


def center_sim(**kw):
    sim = Sim(make_world(CENTER_WORLD), objects=[Obj(1, 3, 2, 0, 0, False)], party=[mon(3), mon(0)], **kw)
    sim.dialog = ("Welcome! We restore your Pokemon to full health. Would you like to rest your Pokemon?", True)
    sim.after_choose = lambda: setattr(sim.s, "party", [mon(20), mon(20)])
    return sim


def test_heal_travels_walks_across_the_counter_and_says_yes():
    sim = center_sim()

    def healed():
        sim.s.party = [mon(20), mon(20)]
    sim.after_choose = healed
    r = sim.heal_at_center()
    assert r["status"] == "done" and r["reason"] == "healed" and r["healed"] is True
    assert sim.travels == ["pokemon_center"]
    assert sim.walks == [(3, 4, True, False)] and sim.interacts == ["up"] and sim.chooses == [0]
    assert [m["hp"] for m in r["party_hp"]["before"]] == [3, 0]
    assert [m["hp"] for m in r["party_hp"]["after"]] == [20, 20]
    assert r["steps"] == 7 + 3 + 2 + 2


def test_heal_passes_confirm_to_the_walk():
    for confirm in (False, True):
        sim = center_sim()
        sim.heal_at_center(confirm=confirm)
        assert sim.confirms == [confirm] and sim.walk_confirms == [True]     # the walk to the nurse is indoors
    sim = center_sim()
    sim.heal_at_center()
    assert sim.confirms == [False]


def test_heal_fails_when_the_party_is_still_hurt_after_the_nurse():
    sim = center_sim()
    sim.after_choose = lambda: None
    r = sim.heal_at_center()
    assert r["status"] == "failed" and r["reason"] == "not_healed" and r["healed"] is False
    assert "3/20" in r["hint"] and sim.chooses == [0]


def test_heal_fails_when_a_status_is_left():
    sim = center_sim()
    sim.after_choose = lambda: setattr(sim.s, "party", [mon(20), NS(**{**vars(mon(20)), "status": 8})])
    assert sim.heal_at_center()["reason"] == "not_healed"


def test_heal_ignores_eggs_but_an_unreadable_slot_is_unverified():
    sim = center_sim()
    sim.after_choose = lambda: setattr(sim.s, "party", [mon(20), NS(**{**vars(mon(0)), "is_egg": True})])
    assert sim.heal_at_center()["reason"] == "healed"
    sim = center_sim()
    sim.after_choose = lambda: setattr(sim.s, "party", [mon(20), {"bad_checksum": True}])
    r = sim.heal_at_center()
    assert r["status"] == "done" and r["reason"] == "healed_unverified" and "healed" not in r


def test_heal_does_not_answer_another_prompt():
    sim = center_sim()
    sim.dialog = ("Would you like to buy a Potion?", True)
    r = sim.heal_at_center()
    assert r["status"] == "interrupted" and r["reason"] == "unexpected_prompt" and sim.chooses == []
    assert r["healed"] is False


def test_heal_reads_only_the_open_prompts_own_message():
    """As _field_move: an earlier page (the hint) naming a heal does not make another question the nurse's."""
    sim = center_sim()
    sim.dialog = ("Would you like to buy a Potion?", True)
    sim.interact = lambda direction=None: (setattr(sim.s, "text", "Would you like to buy a Potion?"),
                                           setattr(sim.s, "mode", "dialogue"),
                                           {"status": "interrupted", "reason": "choice_prompt", "steps": 2,
                                            "hint": "We restore your Pokemon to full health."})[-1]
    r = sim.heal_at_center()
    assert r["reason"] == "unexpected_prompt" and sim.chooses == []


def test_heal_without_a_prompt_fails_and_presses_nothing_more():
    sim = center_sim()
    sim.dialog = ("Hello.", False)
    r = sim.heal_at_center()
    assert r["status"] == "failed" and r["reason"] == "no_heal_prompt" and sim.chooses == []


def test_heal_already_in_a_center_skips_travel():
    sim = center_sim(key=CENTER, pos=(3, 4))
    r = sim.heal_at_center()
    assert r["reason"] == "healed" and sim.travels == [] and sim.walks == []


def test_heal_stops_when_travel_is_interrupted():
    sim = center_sim()
    sim.travel_to = lambda t, fight_trainers=False, confirm=True, detour_limit=1.5: {"status": "interrupted", "reason": "battle", "steps": 4, "legs": []}
    r = sim.heal_at_center()
    assert r["status"] == "interrupted" and r["reason"] == "battle" and sim.interacts == []


def test_heal_nurse_must_be_where_the_extract_says():
    sim = center_sim(key=CENTER, pos=(3, 4))
    sim.s.objects = [Obj(1, 5, 2, 0, 0, False)]
    r = sim.heal_at_center()
    assert r["reason"] == "nurse_not_found" and "(5, 2)" in r["hint"] and sim.interacts == []


def test_heal_a_nurse_off_the_camera_is_walked_to():
    # odyssey-01-6, League lobby 16.10: the nurse not spawned yet (far from the camera), only a clerk live
    sim = center_sim(key=CENTER, pos=(7, 5))
    sim.s.objects = [Obj(2, 6, 1, 0, 0, False)]
    r = sim.heal_at_center()
    assert r["reason"] == "healed" and sim.walks == [(3, 4, True, False)] and sim.interacts == ["up"]


def test_heal_without_counter_stands_next_to_the_nurse():
    sim = Sim(make_world(), key=CENTER, pos=(3, 5), objects=[Obj(1, 3, 2, 0, 0, False)])
    sim.dialog = ("Shall I restore your Pokemon?", True)
    sim.after_choose = lambda: setattr(sim.s, "party", [mon(20)])
    r = sim.heal_at_center()
    assert r["reason"] == "healed" and sim.walks == [(3, 3, True, False)] and sim.interacts == ["up"]


def held_nurse_sim(movement_type, change=None):
    """The nurse (3,2) behind the counter (3,3), walled on her other sides: (3,4) is the only spot; object 4
    (template ``movement_type``) stands on it; ``change(sim)`` runs on the wait."""
    world = make_world(CENTER_WORLD, {(2, 2): (1, 0), (4, 2): (1, 0), (3, 1): (1, 0)})
    world.map.objects = [ObjectEvent(local_id=4, graphics_id=20, x=3, y=4, elevation=0, script=0, flag_id=0,
                                     movement_type=movement_type)]
    sim = Sim(world, key=CENTER, pos=(3, 5), objects=[Obj(1, 3, 2, 0, 0, False), Obj(4, 3, 4, 0, 20, False)])
    sim.dialog = ("Would you like to rest your Pokemon?", True)
    sim.after_choose = lambda: setattr(sim.s, "party", [mon(20)])
    sim.waits = []
    sim.client = NS(advance=lambda n: sim.waits.append(n) or (change and change(sim)))
    return sim


def test_heal_nurse_spot_held_by_an_object_that_never_moves_refuses_at_once():
    sim = held_nurse_sim(8)
    r = sim.heal_at_center()
    assert r["status"] == "failed" and r["reason"] == "nurse_blocked" and r["blocked_by"] == {"local_id": 4, "at": [3, 4]}
    assert "object local id 4 stands on (3,4), the only reachable tile in front of the nurse" in r["hint"]
    assert "heal_at_center(town='<town>')" in r["hint"]
    assert sim.waits == [] and sim.walks == [] and sim.interacts == []


def test_heal_waits_once_for_a_wanderer_on_the_nurse_spot():
    sim = held_nurse_sim(2, change=lambda sim: sim.s.objects.pop())
    r = sim.heal_at_center()
    assert r["reason"] == "healed" and sim.waits == [300] and sim.walks == [(3, 4, True, False)]
    sim = held_nurse_sim(2)
    r = sim.heal_at_center()
    assert r["reason"] == "nurse_blocked" and sim.waits == [300] and sim.walks == []


def test_heal_a_dialogue_that_starts_during_the_wait_is_handed_back():
    sim = held_nurse_sim(2, change=lambda sim: (setattr(sim.s, "mode", "dialogue"), setattr(sim.s, "text", "Hi!")))
    r = sim.heal_at_center()
    assert r["reason"] == "not_in_overworld" and "Hi!" in r["hint"] and sim.walks == [] and sim.interacts == []


# -- heal_at_center: which Center, and never a silent walk past trainers (tides-03: Route 102 wipe)
TWO = PLACES + [{"kind": "pokemon_center", "map": "0.6", "town": "Far Town", "object": {"x": 3, "y": 2, "local_id": 1}}]
RICK = {"trainer": "Bug Catcher Rick", "at": [5, 3], "team": ["Wurmple Lv4", "Ledyba Lv4"], "map": "0.0"}


def two_center_sim(routes, **kw):
    sim = center_sim(**kw)
    sim._nav = lambda: NS(places=TWO)
    sim.route_calls = []

    def routes_fn(keys, s, limit=4):
        sim.route_calls.append(sorted(keys))
        return [r for r in routes if r["map"] in keys][:limit]

    def travel(target, fight_trainers=False, confirm=True, detour_limit=1.5):
        sim.travels.append(target)
        sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = target[0], target[1], 3, 5
        return {"status": "done", "reason": "reached", "steps": 30, "legs": []}
    sim._routes = routes_fn
    sim.travel_to = travel
    return sim



def test_heal_refuses_a_stale_world_graph_before_any_route_or_walk():
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": []}])
    sim._graph_stale = lambda: True
    r = sim.heal_at_center()
    assert (r["status"], r["reason"]) == ("failed", "world_graph_stale") and "nuz extract" in r["hint"]
    assert sim.route_calls == [] and sim.travels == [] and sim.walks == []

def test_heal_offers_a_far_center_whose_way_no_trainer_sees_and_walks_nothing():
    """Task 18 review: a default pick that is not the nearest Center is offered (choose_center), never walked."""
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [RICK]},
                          {"map": "0.6", "steps": 30, "trainers_on_path": []}])
    r = sim.heal_at_center()
    assert sim.route_calls == [["0.5", "0.6"]] and sim.travels == [] and sim.walks == [] and r["steps"] == 0
    assert (r["status"], r["reason"]) == ("interrupted", "choose_center") and "town=" in r["hint"]
    assert r["center"]["town"] == "Far Town" and r["center"]["steps"] == 30 and r["center"]["trainers_on_path"] == []
    assert "Town" in r["center"]["why"] and "Bug Catcher Rick" in r["center"]["why"]
    assert [c["steps"] for c in r["centers"]] == [12, 30] and "scripted blocks" in r["steps_note"]
    assert sim.heal_at_center(town="Far Town")["reason"] == "healed" and sim.travels == [[0, 6]]


def test_heal_refuses_at_once_when_every_way_crosses_a_trainers_sight():
    rival = {**RICK, "trainer": "Youngster Calvin", "team": ["Zigzagoon Lv5"]}
    routes = [{"map": "0.5", "steps": 12, "trainers_on_path": [RICK]},
              {"map": "0.6", "steps": 30, "trainers_on_path": [RICK, rival]}]
    sim = two_center_sim(routes)
    r = sim.heal_at_center()
    assert r["status"] == "interrupted" and r["reason"] == "trainer_ahead" and r["steps"] == 0
    assert sim.travels == [] and sim.walks == [] and sim.interacts == []
    assert r["center"]["town"] == "Town" and r["center"]["trainers_on_path"] == [RICK]
    assert "Bug Catcher Rick" in r["hint"] and "Wurmple Lv4" in r["hint"]
    assert "use_item" in r["hint"] and "fight_trainers=True" in r["hint"]
    sim = two_center_sim(routes)
    assert sim.heal_at_center(fight_trainers=True)["reason"] == "healed" and sim.travels == [[0, 5]]



def test_heal_names_a_battle_trigger_as_one_that_may_start_and_its_own_narrow_way():
    """Round 4 live re-check N5: the stop named the rival trigger like a trainer, without "may start" or walk_to."""
    trig = {"trainer": "Pkmn Trainer May", "at": [16, 53], "map": "0.0", "unread_var":
            "it runs only while variable 0x405a is 7, which is not read",
            "trigger": {"at": [16, 53], "kind": "scene", "battle": "trainer", "what": "w"}}
    ahead = {**trig, "at": [4, 4], "map": "0.9"}
    ahead.pop("unread_var")
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [trig, ahead]}])
    r = sim.heal_at_center()
    assert r["reason"] == "trainer_ahead" and sim.travels == [] and sim.walks == []
    assert ("the step trigger at (16, 53) on map 0.0, which may start a battle with Pkmn Trainer May (it runs only "
            "while variable 0x405a is 7, which is not read) (walk_to(16, 53) to exactly that tile steps onto it, then "
            "call heal_at_center again)") in r["hint"]
    assert "the step trigger at (4, 4) on map 0.9, which starts a battle" in r["hint"]
    assert "walk_to(4, 4) to exactly that tile steps onto it once you are on map 0.9" in r["hint"]

def test_heal_ranks_a_double_trainer_like_any_and_a_two_trainer_tile_last():
    """D-156: a doubleBattle trainer is one trainer like any; a way across a tile two trainers see ranks last."""
    twins = {**RICK, "trainer": "Twins Gina & Mia", "double": True}
    rival = {**RICK, "trainer": "Youngster Calvin", "team": ["Zigzagoon Lv5"]}
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [twins]},
                          {"map": "0.6", "steps": 30, "trainers_on_path": [RICK, rival]}])
    assert sim.heal_at_center(fight_trainers=True)["reason"] == "healed" and sim.travels == [[0, 5]]
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [RICK, rival], "two_trainers": True},
                          {"map": "0.6", "steps": 30, "trainers_on_path": [RICK, rival, twins]}])
    r = sim.heal_at_center(fight_trainers=True)       # the pick (0.6) is not the nearest: offered, not walked
    assert r["reason"] == "choose_center" and r["center"]["map"] == "0.6" and sim.travels == []


def test_heal_two_trainer_stop_resumes():
    """D-179: the travel's two-trainer stop is passed on with a resume (fight_trainers=True crosses it)."""
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [RICK], "two_trainers": True}])
    sim.travel_to = lambda t, fight_trainers=False, confirm=True, detour_limit=1.5: {"status": "interrupted", "reason": "trainer_ahead",
                                                                   "double": True, "two_trainers": True,
                                                                   "resume": "call travel_to again with the same target and fight_trainers=True to continue from here"}
    r = sim.heal_at_center(fight_trainers=True)
    assert r["two_trainers"] is True and r["double"] is True and "again with fight_trainers=True" in r["resume"]


def test_heal_door_stop_names_the_travel_that_can_try_it():
    """Review of a5d0b6b: heal_at_center takes no try_doors: the hint names travel_to."""
    from pipeline.exec.travel import TRY_DOORS
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": []}])
    sim.travel_to = lambda t, **kw: {"status": "interrupted", "reason": "door_condition_unknown", "steps": 0,
                                         "doors": [{"map": "0.1", "at": [3, 3], "needs": ["flag 0x50 set"]}],
                                         "hint": "nothing was pressed: the way goes through the door at (3, 3) of map 0.1, "
                                                 "which opens only flag 0x50 set" + TRY_DOORS}
    r = sim.heal_at_center()
    assert r["reason"] == "door_condition_unknown" and r["doors"]
    assert "Call again" not in r["hint"] and "travel_to([0, 5], try_doors=True), then call the tool again" in r["hint"]
    assert r["resume"] == "walk there with travel_to first (see hint), then call heal_at_center again"


HOENN = [{"kind": "pokemon_center", "map": "0.5", "town": "Lavaridge Town", "object": {"x": 3, "y": 2, "local_id": 1}},
         {"kind": "pokemon_center", "map": "0.6", "town": "Fallarbor Town", "object": {"x": 3, "y": 2, "local_id": 1}}]
HOENN_ROUTES = [{"map": "0.5", "steps": 20, "trainers_on_path": [RICK]},
                {"map": "0.6", "steps": 300, "trainers_on_path": []}]


def test_heal_lists_every_center_and_offers_a_far_pick_without_a_town():
    """audit r6 #8: the tool lists the Centers so the player picks; without town the pick stays no-trainer-first, and
    a pick 300 steps away over a Center 20 steps away is offered, not walked (Task 18 review)."""
    sim = two_center_sim(HOENN_ROUTES)
    sim._nav = lambda: NS(places=HOENN)
    r = sim.heal_at_center()
    assert r["reason"] == "choose_center" and sim.travels == [] and r["center"]["town"] == "Fallarbor Town"
    assert "Lavaridge Town, 20 steps" in r["hint"] and "town=" in r["hint"]
    assert r["centers"] == [{"town": "Lavaridge Town", "map": "0.5", "steps": 20, "trainers_on_path": [RICK]},
                            {"town": "Fallarbor Town", "map": "0.6", "steps": 300, "trainers_on_path": []}]
    assert "town=" in r["center"]["why"]


def test_heal_goes_to_the_named_town():
    sim = two_center_sim(HOENN_ROUTES)
    sim._nav = lambda: NS(places=HOENN)
    r = sim.heal_at_center(fight_trainers=True, town="Lavaridge Town")
    assert r["reason"] == "healed" and sim.travels == [[0, 5]] and r["center"]["town"] == "Lavaridge Town"
    assert "centers" not in r
    sim = two_center_sim(HOENN_ROUTES)
    sim._nav = lambda: NS(places=HOENN)
    r = sim.heal_at_center(town="Lavaridge Town Pokémon Center")
    assert r["reason"] == "trainer_ahead" and sim.travels == [] and "Bug Catcher Rick" in r["hint"]
    assert r["center"]["town"] == "Lavaridge Town" and [c["town"] for c in r["centers"]] == ["Lavaridge Town", "Fallarbor Town"]
    assert "steps_note" in r


def test_heal_unknown_town_is_a_bad_target_and_presses_nothing():
    sim = two_center_sim(HOENN_ROUTES)
    sim._nav = lambda: NS(places=HOENN)
    r = sim.heal_at_center(town="Nowhere")
    assert r["status"] == "failed" and r["reason"] == "bad_target"
    assert r["towns"] == ["Fallarbor Town", "Lavaridge Town"]
    assert sim.travels == [] and sim.walks == [] and sim.interacts == [] and sim.route_calls == []


def test_heal_in_another_center_travels_to_the_named_town():
    sim = two_center_sim(HOENN_ROUTES, key="0.6", pos=(3, 4))
    sim._nav = lambda: NS(places=HOENN)
    r = sim.heal_at_center(fight_trainers=True, town="Lavaridge Town")
    assert r["reason"] == "healed" and sim.travels == [[0, 5]]


def test_hurt_party_with_potions_is_told_to_use_them_here():
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [RICK]}])
    sim._read_bag = lambda: {"Items": [{"id": 28, "name": "Potion", "qty": 4}, {"id": 99, "name": "Escape Rope", "qty": 1}],
                             "Poke Balls": [{"id": 4, "name": "Poke Ball", "qty": 5}], "Berries": "not_discovered"}
    sim._item_table = lambda: {28: {"name": "Potion", "effect": {"heal_hp": 20}}, 99: {"name": "Escape Rope"},
                               4: {"name": "Poke Ball"}}
    r = sim.heal_at_center()
    assert r["reason"] == "trainer_ahead"
    assert "Potion x4" in r["hint"] and "Escape Rope" not in r["hint"] and "use_item" in r["hint"]
    sim.travel_to = lambda t, fight_trainers=False, confirm=True, detour_limit=1.5: {"status": "interrupted", "reason": "dialogue", "steps": 11}
    r = sim.heal_at_center(fight_trainers=True)
    assert r["reason"] == "dialogue" and "Potion x4" in r["hint"]


def test_an_interrupted_heal_does_not_look_like_a_heal():
    sim = center_sim()
    sim.travel_to = lambda t, fight_trainers=False, confirm=True, detour_limit=1.5: {"status": "interrupted", "reason": "dialogue", "steps": 11, "legs": []}
    r = sim.heal_at_center()
    assert r["status"] == "interrupted" and r["healed"] is False
    assert "before" not in r["party_hp"] and "after" not in r["party_hp"]
    assert [m["hp"] for m in r["party_hp"]["now"]] == [3, 0]
    assert "still hurt" in r["hint"]


def test_pacing_pair_keeps_out_of_an_unbeaten_trainers_sight():
    sim = Sim(make_world(GRASS), pos=(4, 5))
    sim._watchers = lambda s, w, objects=None: [{"tiles": {(3, 3), (4, 3)}, "at": [3, 1], "trainer": "Bug Catcher"}]
    assert sim._pace_pair(sim.world, sim.s, "land", False)[0] == (6, 5)


# -- the heal hint names a status and its cure (tides-04 item 68: a poisoned lead was offered Potions)
PSN = 1 << 3
CURES = {43: {"id": 43, "name": "Antidote", "effect": {"cure": ["poison"]}, "sources": [{"type": "shop"}]},
         48: {"id": 48, "name": "Full Heal", "effect": {"cure": ["poison", "burn", "freeze", "sleep", "paralysis"]},
              "sources": [{"type": "shop"}]},
         28: {"id": 28, "name": "Potion", "effect": {"heal_hp": 20}}}


def poisoned_sim(bag, ability=None, field_poison="none", hp=18):
    ids = {v["name"]: k for k, v in CURES.items()}
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [RICK]}])
    sim.s.party = [NS(species=285, nickname="Bowline", hp=hp, max_hp=20, level=9, status=PSN)]
    sim.profile = NS(mechanics={"field_poison": {"kind": field_poison}})
    sim._item_table = lambda: CURES
    sim._read_bag = lambda: {"Medicine": [{"id": ids[n], "name": n, "qty": q} for n, q in bag.items()]}
    sim._bag_qty = lambda rec: bag.get(rec["name"], 0)
    sim._ability = lambda m: ability
    return sim


def test_heal_hint_names_the_poison_and_the_antidote_in_the_bag():
    r = poisoned_sim({"Antidote": 1, "Full Heal": 1, "Potion": 3}).heal_at_center()
    assert r["reason"] == "trainer_ahead"
    assert "Bowline (slot 0) is poisoned" in r["hint"] and "use_item Antidote (in the bag)" in r["hint"]
    assert "Full Heal" not in r["hint"] and "Potion" not in r["hint"]       # 18/20: not hurt by HP
    assert "poison does not hurt it outside battle here" in r["hint"]
    assert r["party_hp"]["now"][0]["status"] == "poisoned"
    low = poisoned_sim({"Antidote": 1, "Potion": 3}, hp=6).heal_at_center()["hint"]
    assert "Potion x3" in low and "use_item Antidote" in low and "Antidote x1" not in low


def test_heal_hint_cure_falls_back_to_full_heal_then_the_center_and_a_mart():
    assert "use_item Full Heal (in the bag)" in poisoned_sim({"Full Heal": 2}).heal_at_center()["hint"]
    hint = poisoned_sim({}).heal_at_center()["hint"]
    assert "no cure in the bag" in hint and "Pokémon Center" in hint and "buy Antidote at a Mart" in hint
    assert "1 HP every 4 steps" in poisoned_sim({}, field_poison="steps").heal_at_center()["hint"]
    assert "unknown" in poisoned_sim({}, field_poison=None).heal_at_center()["hint"]


def test_heal_hint_lists_a_poison_heal_member_with_the_ability_fact_and_the_antidote():
    hint = poisoned_sim({"Antidote": 1}, ability="Poison Heal").heal_at_center()["hint"]
    assert "Bowline (slot 0) is poisoned (poison does not hurt it outside battle here; Poison Heal: heals 1/8" in hint
    assert "use_item Antidote (in the bag)" in hint and "do not" not in hint and "harmless" not in hint


def test_heal_hint_lists_a_burned_guts_member_with_the_drain_fact():
    sim = poisoned_sim({"Full Heal": 1}, ability="Guts")
    sim.s.party[0].status = 1 << 4
    hint = sim.heal_at_center()["hint"]
    assert ("Bowline (slot 0) is burned (Guts: Attack x1.5 while it has a status (a burn does not halve it); "
            "the burn still costs HP each turn): use_item Full Heal") in hint


def test_pacing_pair_never_steps_onto_a_warp():
    from pipeline.world.mapdata import Warp
    sim = Sim(make_world({(3, 3): B.MB_TALL_GRASS, (3, 2): B.MB_LADDER}), pos=(3, 3))
    sim.world.map.warps = [Warp(3, 2, 0, 0, 1, 1)]          # a ladder above the only grass tile
    assert sim._pace_pair(sim.world, sim.s, "land", False) == [(3, 3), (3, 4)]


def test_a_reachable_tile_with_no_free_neighbour_is_said_so():
    from pipeline.world.mapdata import Warp
    sim = Sim(make_world({(3, 3): B.MB_TALL_GRASS, (3, 2): B.MB_LADDER}, {(2, 3): (1, 0), (4, 3): (1, 0), (3, 4): (1, 0)}),
              pos=(3, 2))
    sim.world.map.warps = [Warp(3, 2, 0, 0, 1, 1)]          # the only way in is a ladder tile
    assert sim._pace_pair(sim.world, sim.s, "land", False) == ((3, 3), None, "no_free_neighbour")
    r = sim.find_encounter("land")
    assert r["reason"] == "no_free_tile_to_pace" and "(3, 3) can be reached" in r["hint"] and sim.walks == []


def test_heal_detour_limit_reaches_the_walk_to_the_nurse():
    sim = center_sim(key=CENTER, pos=(3, 5))
    sim.heal_at_center(detour_limit=None)
    assert sim.walks and sim.detour_limits == [None]


def test_heal_detour_stop_resumes_with_either_choice():
    sim = center_sim()
    sim.travel_to = lambda t, fight_trainers=False, confirm=True, detour_limit=1.5: {
        "status": "interrupted", "reason": "trainer_ahead", "steps": 0, "detour": True,
        "resume": "call travel_to again with the same target and fight_trainers=True (or detour_limit=None to walk around) to continue from here"}
    r = sim.heal_at_center()
    assert r["detour"] is True and "fight_trainers=True" in r["resume"] and "detour_limit=None" in r["resume"]
    assert r["resume"].startswith("call heal_at_center again with fight_trainers=True")


def test_heal_trainer_stop_passes_on_the_trainers_team_and_bag():
    sim = center_sim()
    seen = {"on_path": [{"trainer": "Hiker Ed", "team": ["Geodude Lv9 @ Oran Berry"], "items": ["Potion"]}]}
    sim.travel_to = lambda t, fight_trainers=False, confirm=True, detour_limit=1.5: {
        "status": "interrupted", "reason": "trainer_ahead", "steps": 0, "trainers": seen}
    assert sim.heal_at_center()["trainers"] == seen


def test_heal_town_takes_the_centers_map_id():
    sim = two_center_sim(HOENN_ROUTES)
    sim._nav = lambda: NS(places=HOENN)
    r = sim.heal_at_center(town=" 0.6")
    assert r["reason"] == "healed" and sim.travels == [[0, 6]]


def test_heal_named_town_beyond_the_listed_routes_is_routed_on_its_own():
    """The listing routes CENTERS_LISTED Centers; a named town outside them gets its own _routes call."""
    places = [{"kind": "pokemon_center", "map": f"0.{i}", "town": f"Town {i}", "object": {"x": 3, "y": 2, "local_id": 1}}
              for i in range(1, 8)]
    routes = [{"map": f"0.{i}", "steps": 10 * i, "trainers_on_path": []} for i in range(1, 8)]
    sim = two_center_sim(routes)
    sim._nav = lambda: NS(places=places)
    r = sim.heal_at_center(town="Town 7")
    assert sim.route_calls == [[f"0.{i}" for i in range(1, 8)], ["0.7"]]
    assert "centers" not in r and r["center"]["town"] == "Town 7" and r["reason"] == "healed" and sim.travels == [[0, 7]]


def test_heal_named_town_without_a_route_travels_to_its_center():
    sim = two_center_sim([])
    sim._nav = lambda: NS(places=HOENN)
    r = sim.heal_at_center(town="Fallarbor Town")
    assert r["reason"] == "healed" and sim.travels == [[0, 6]] and "centers" not in r


def test_heal_detour_stop_on_the_walk_to_the_nurse_resumes():
    sim = center_sim(key=CENTER, pos=(3, 5))
    sim.walk_to = lambda x, y, **kw: {"status": "interrupted", "reason": "trainer_ahead", "steps": 0, "detour": True}
    r = sim.heal_at_center()
    assert r["detour"] is True and "detour_limit=None" in r["resume"]


def test_heal_trainer_stop_carries_the_trainers_bag():
    """Task 20 review: the stop before the walk keeps the whole trainer (team, bag), in `center` (and in `centers`, D-291)."""
    ed = {**RICK, "items": ["Hyper Potion"]}
    r = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [ed]}]).heal_at_center()
    assert r["reason"] == "trainer_ahead"
    assert r["center"]["trainers_on_path"][0]["items"] == ["Hyper Potion"]
    assert r["centers"] and "steps_note" in r


def test_heal_lists_centers_on_choose_center_and_no_path_with_the_steps_note():
    """D-291: only a pick the player must make carries `centers`, and `steps_note` travels with it."""
    r = two_center_sim(HOENN_ROUTES).heal_at_center()
    assert r["reason"] == "choose_center" and len(r["centers"]) == 2 and "scripted blocks" in r["steps_note"]
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": []}])
    sim.travel_to = lambda t, **kw: {"status": "failed", "reason": "no_path", "steps": 0, "legs": []}
    r = sim.heal_at_center()
    assert (r["status"], r["reason"]) == ("failed", "no_path")
    assert [c["steps"] for c in r["centers"]] == [12] and "scripted blocks" in r["steps_note"]


def test_heal_other_results_carry_center_only_no_centers_and_no_steps_note():
    """D-291: done, a wild-battle stop and a dialogue stop have `center`, never `centers` / `steps_note`; trainer_ahead lists them."""
    routes = [{"map": "0.5", "steps": 12, "trainers_on_path": []}, {"map": "0.6", "steps": 30, "trainers_on_path": []}]
    results = [two_center_sim(routes).heal_at_center()]                              # done
    sim = two_center_sim(routes)
    sim.travel_to = lambda t, **kw: {"status": "interrupted", "reason": "battle", "steps": 4, "legs": []}
    results.append(sim.heal_at_center())                                             # wild battle
    sim = two_center_sim(routes)
    sim.travel_to = lambda t, **kw: {"status": "interrupted", "reason": "dialogue", "steps": 1, "legs": []}
    results.append(sim.heal_at_center())                                             # dialogue
    assert [r["reason"] for r in results] == ["healed", "battle", "dialogue"]
    for r in results:
        assert "centers" not in r and "steps_note" not in r and r["center"]["town"] == "Town"
    r = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": [RICK]}]).heal_at_center()
    assert r["reason"] == "trainer_ahead" and r["center"]["town"] == "Town" and r["centers"] and "steps_note" in r


def test_heal_passes_interacts_refusals_and_a_move_through_with_their_own_hint():
    for status, reason in (("failed", "door_ahead"), ("failed", "facing_unknown"), ("failed", "tiles_unread"),
                           ("interrupted", "moved")):
        sim = center_sim()
        sim.interact = lambda d=None, st=status, why=reason: {"status": st, "reason": why, "steps": 0, "hint": f"{why} hint"}
        r = sim.heal_at_center()
        assert (r["status"], r["reason"]) == (status, reason) and r["hint"].startswith(f"{reason} hint") and sim.chooses == []


# -- step triggers (Task 18)
@pytest.mark.parametrize("keys, unread, reachable", [({734}, set(), True), (None, set(), False), (set(), set(), False),
                                                     ({1}, {734}, False)])
def test_land_grass_behind_an_item_gate_is_reachable_only_with_the_item_known_held(keys, unread, reachable):
    """An unread bag, or an unread pocket of the item, keeps the gate closed (as travel's gate) and the refusal says so."""
    from pipeline.exec.travel import GateView

    gate = {"from": "0.0:0", "to": "0.0:1", "kind": "gate", "gate": "item:734", "at": [2, 3], "map": "0.0"}
    sim = _graph_sim([gate])
    sim._gate_view = lambda s: GateView(key_items=keys, unread=unread)
    sim.battle_after = 1
    r = sim.find_encounter("land")
    assert r["reason"] == ("battle" if reachable else "no_reachable_encounter_tiles")
    if keys is None or unread:
        assert "the bag could not be read" in r["hint"]


def test_pacing_pair_keeps_off_a_step_trigger_the_walk_costs():
    sim = Sim(make_world(GRASS), pos=(4, 5))
    sim._step_triggers = lambda s: ({}, {(3, 3): {0}, (4, 3): {0}})
    assert sim._pace_pair(sim.world, sim.s, "land", False)[0] == (6, 5)
    sim._step_triggers = lambda s: ({}, {(3, 3): {4}, (4, 3): {4}})          # another elevation: no matter
    assert sim._pace_pair(sim.world, sim.s, "land", False)[0] != (6, 5)


ASH = 0x24
ROM_ATTRS = {"encounter": [B.MB_TALL_GRASS, ASH], "surfable": []}


def test_land_paces_on_ash_grass_by_the_roms_tile_table():
    """Round 2 fault 7: find_encounter said no encounter tiles on a route of ash-covered grass."""
    world = make_world({(3, 3): ASH, (4, 3): ASH})
    r = Sim(world).find_encounter("land")
    assert r["reason"] == "no_encounter_tiles" and r["tiles_basis"] == "hand list"      # no table: today's list
    world.tile_attrs = ROM_ATTRS
    sim = Sim(world)
    sim.battle_after = 2
    r = sim.find_encounter("land")
    assert r["reason"] == "battle" and [(w[0], w[1]) for w in sim.walks] == [(3, 3), (4, 3)] and "tiles_basis" not in r
    world.tile_attrs = {"encounter": [], "surfable": []}
    r = Sim(world).find_encounter("land")
    assert r["reason"] == "no_encounter_tiles" and "by the ROM's tile table" in r["hint"]


# -- the surf bit, confirmed by the tool's own Surf -----------------------------------------------------
def _surf_sim(confirmed, surfing, water=True):
    from pipeline.rom.profile import Profile
    sim = Sim(make_world({(1, 1): B.MB_OCEAN_WATER if water else B.MB_TALL_GRASS}), pos=(1, 1), surfing=surfing)
    sim.profile = Profile("rom-x", "sha", "emerald", "expansion", layouts={
        "PlayerAvatar": {"flags_off": 0, "surf_bit": 8, "surf_bit_confirmed": confirmed},
        "PlayerAvatar.evidence": {"surf_bit": "prior"}})
    sim.s.frame = 77
    return sim


def test_confirm_surf_bit_saves_the_profile_once(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr("pipeline.rom.profile.rom_dir", lambda rom_id: tmp_path / rom_id)
    sim = _surf_sim(False, True)
    assert sim._confirm_surf_bit(sim._state()) == {"surf_bit_confirmed": True}
    saved = json.loads((tmp_path / "rom-x" / "profile.json").read_text())["layouts"]
    assert saved["PlayerAvatar"]["surf_bit_confirmed"] is True
    assert saved["PlayerAvatar.evidence"]["surf_bit"].startswith(
        "read set right after the tool's own Surf at 0.0 (1,1), frame 77 (bit 0x08")
    (tmp_path / "rom-x" / "profile.json").unlink()
    assert sim._confirm_surf_bit(sim._state()) == {}          # once per ROM
    assert not (tmp_path / "rom-x" / "profile.json").exists()


def test_confirm_surf_bit_keeps_what_an_extraction_wrote_to_the_file_since(tmp_path, monkeypatch):
    """Review of a8d0437: only the confirmation keys are written over the profile on disk."""
    import json

    from pipeline.rom import profile as profile_io
    monkeypatch.setattr("pipeline.rom.profile.rom_dir", lambda rom_id: tmp_path / rom_id)
    sim = _surf_sim(False, True)
    newer = profile_io.from_dict({**profile_io.to_dict(sim.profile), "layouts": {
        "PlayerAvatar": {"flags_off": 0, "surf_bit": 8, "surf_bit_confirmed": False}, "Other": {"size": 9}}})
    profile_io.save_profile(newer)
    assert sim._confirm_surf_bit(sim._state()) == {"surf_bit_confirmed": True}
    saved = json.loads((tmp_path / "rom-x" / "profile.json").read_text())["layouts"]
    assert saved["Other"] == {"size": 9} and saved["PlayerAvatar"]["surf_bit_confirmed"] is True
    assert saved["PlayerAvatar.evidence"]["surf_bit"].startswith("read set right after")


def test_an_unconfirmed_surf_bit_read_set_on_land_is_said():
    sim = _surf_sim(False, True, water=False)
    assert "reads set on land" in sim._surf_contradiction(sim._state())["surf_bit_unconfirmed"]
    sim = _surf_sim(False, False, water=False)
    assert sim._surf_contradiction(sim._state()) == {}


def test_confirm_surf_bit_read_clear_or_not_on_water_changes_nothing(monkeypatch):
    monkeypatch.setattr("pipeline.rom.profile.save_profile", lambda p: pytest.fail("saved"))
    sim = _surf_sim(False, False)
    assert sim._confirm_surf_bit(sim._state()) == {"surf_bit_unconfirmed": "read clear while surfing"}
    sim = _surf_sim(False, True, water=False)
    assert "not plainly water" in sim._confirm_surf_bit(sim._state())["surf_bit_unconfirmed"]
    assert sim.profile.layouts["PlayerAvatar"]["surf_bit_confirmed"] is False


def test_confirm_surf_bit_a_failed_save_is_said(monkeypatch):
    def boom(p):
        raise OSError("read-only")
    monkeypatch.setattr("pipeline.rom.profile.save_profile", boom)
    sim = _surf_sim(False, True)
    r = sim._confirm_surf_bit(sim._state())
    assert r["surf_bit_confirmed"] is True and "read-only" in r["surf_bit_unsaved"]


def test_a_confirmed_surf_bit_that_disagrees_with_the_tile_is_said_not_undone():
    sim = _surf_sim(True, True, water=False)          # reads surfing on a land tile
    r = sim._surf_contradiction(sim._state())
    assert "reads set" in r["surf_bit_contradiction"] and "land by the map data" in r["surf_bit_contradiction"]
    sim = _surf_sim(True, False)                      # reads clear on water, right after the tool's own Surf
    assert "reads clear" in sim._confirm_surf_bit(sim._state())["surf_bit_contradiction"]
    assert sim.profile.layouts["PlayerAvatar"]["surf_bit_confirmed"] is True
    assert _surf_sim(True, True)._surf_contradiction(_surf_sim(True, True)._state()) == {}
    unconfirmed = _surf_sim(False, True, water=False)      # never a contradiction: said as unconfirmed (review)
    assert "surf_bit_contradiction" not in unconfirmed._surf_contradiction(unconfirmed._state())


def test_no_surf_contradiction_underwater_on_seaweed():
    """Fix round 6 review: underwater the surf bit is clear over seaweed, a water tile by the ROM's table."""
    sim = _surf_sim(True, False)                      # confirmed bit, read clear, on a water tile
    assert "surf_bit_contradiction" in sim._surf_contradiction(sim._state())
    sim._is_underwater = lambda s, w: (True, False)
    assert sim._surf_contradiction(sim._state()) == {}


def test_the_no_table_refusal_trusts_the_encounter_data_over_older_area_data(tmp_path, monkeypatch):
    """Review of 38be368: areas older than the encounters (a partial re-extract) must not refuse a map that has a table."""
    import json
    cave = {(x, y): B.MB_CAVE for x in range(W) for y in range(H)}
    monkeypatch.setattr("pipeline.rom.profile.rom_dir", lambda rom_id: tmp_path / rom_id)
    (tmp_path / "rom-x" / "extracted").mkdir(parents=True)
    (tmp_path / "rom-x" / "extracted" / "encounters.json").write_text(json.dumps(
        {"0.7": {"methods": {"land": {"rate": 10}}}, "0.0": {"methods": {"water": {"rate": 4}}}}))
    sim = Sim(make_world(cave))
    sim.profile = NS(rom_id="rom-x", layouts={})
    sim._nav = lambda: NS(places=PLACES, areas={"town": TOWN}, map_names={})
    sim.s.map_num = 7                                     # no area lists 0.7, the encounters do: it paces
    sim.battle_after = 1
    assert sim.find_encounter("land")["reason"] == "battle"
    sim = Sim(make_world(cave))
    sim.profile = NS(rom_id="rom-x", layouts={})
    sim._nav = lambda: NS(places=PLACES, areas={"town": TOWN}, map_names={})
    r = sim.find_encounter("land")                        # the areas give 0.0 land, the encounters do not
    assert r["reason"] == "no_encounter_tiles" and sim.walks == []


@pytest.mark.parametrize("species,reason", [([0, 0], "no_encounter_tiles"), ([0, 7], "battle")])
def test_a_land_table_of_species_0_is_no_table(tmp_path, monkeypatch, species, reason):
    import json
    from pipeline.exec.travel import Nav
    from pipeline.world.graph import Graph
    ext = tmp_path / "rom-x" / "extracted"
    ext.mkdir(parents=True)
    monkeypatch.setattr("pipeline.rom.profile.rom_dir", lambda rom_id: tmp_path / rom_id)
    tabs = {"land": {"slots": [{"species": s, "min": 2, "max": 3} for s in species]}}
    (ext / "world_graph.json").write_text(json.dumps(Graph(nodes=[], edges=[]).to_json()))
    (ext / "areas.json").write_text(json.dumps({"areas": [{"id": "town", "name": "Town", "maps": ["0.0"],
                                                           "by_map": {"0.0": tabs}}]}))
    for enc in ({"0.0": {"methods": tabs}}, None):          # the encounters; without them the areas decide
        (ext / "encounters.json").write_text(json.dumps(enc))
        sim = Sim(make_world({(x, y): B.MB_CAVE for x in range(W) for y in range(H)}))
        sim.profile = NS(rom_id="rom-x", layouts={})
        sim._nav = lambda: Nav.load(ext)
        sim.battle_after = 1
        assert sim.find_encounter("land")["reason"] == reason, enc


def test_a_map_whose_area_data_has_no_table_for_the_method_is_refused_before_pacing():
    """Review of 0455389: a cave map with no table paced for the whole step budget."""
    cave = {(x, y): B.MB_CAVE for x in range(W) for y in range(H)}
    sim = Sim(make_world(cave))
    sim._nav = lambda: NS(places=PLACES, areas={"town": TOWN}, map_names={})
    sim.s.map_num = 7                                     # 0.7: in no area's by_map
    r = sim.find_encounter("land")
    assert r["reason"] == "no_encounter_tiles" and "no land encounter table" in r["hint"] and sim.walks == []
    sim.s.map_num = 0                                     # 0.0 has a land table: it paces
    sim.battle_after = 1
    assert sim.find_encounter("land")["reason"] == "battle"
    unread = Sim(make_world(cave))                        # no area data: the tiles decide, as before
    unread.battle_after = 1
    assert unread.find_encounter("land")["reason"] == "battle"


def test_pacing_looks_past_a_walled_off_pocket_of_near_grass_to_the_maps_reachable_grass():
    """Live fault: the nearest 12 grass tiles were in a yard whose fence gap an object stands in (the graph lets that
    object move), so find_encounter said no reachable tile though the map's own grass was a short walk away."""
    grass = {(x, y): B.MB_TALL_GRASS for x in range(5, 8) for y in range(6)} | {(0, 0): B.MB_TALL_GRASS,
                                                                               (1, 0): B.MB_TALL_GRASS}
    sim = Sim(make_world(grass, {(4, y): (1, 0) for y in range(5)}), pos=(3, 5), objects=[Obj(9, 4, 5, 0, 1, False)])
    sim.world.map.objects = [ObjectEvent(local_id=9, graphics_id=1, x=4, y=5, elevation=0, script=0, flag_id=0,
                                         movement_type=8)]       # FACE_DOWN: never moves, a wall in the gap
    assert sim._pace_pair(sim.world, sim.s, "land", False) == [(1, 0), (0, 0)]


def test_pacing_prefers_grass_not_reached_past_a_live_object_that_may_move():
    """Follow-up item 12 (round 4 N1): the object in the day-care fence gap may move (a cost to the planner, not a
    wall), so pacing walked for the yard and bumped it twice; grass reached without passing a live object comes first,
    the yard only when no other grass is left."""
    grass = {(x, y): B.MB_TALL_GRASS for x in range(5, 8) for y in range(6)} | {(0, 0): B.MB_TALL_GRASS,
                                                                               (1, 0): B.MB_TALL_GRASS}
    sim = Sim(make_world(grass, {(4, y): (1, 0) for y in range(5)}), pos=(3, 5), objects=[Obj(9, 4, 5, 0, 1, False)])
    sim.world.map.objects = [ObjectEvent(local_id=9, graphics_id=1, x=4, y=5, elevation=0, script=0, flag_id=0,
                                         movement_type=2)]       # WANDER_AROUND: may step out of the gap
    assert sim._pace_pair(sim.world, sim.s, "land", False) == [(1, 0), (0, 0)]
    yard = {(x, y): B.MB_TALL_GRASS for x in range(5, 8) for y in range(6)}
    sim = Sim(make_world(yard, {(4, y): (1, 0) for y in range(5)}), pos=(3, 5), objects=[Obj(9, 4, 5, 0, 1, False)])
    sim.world.map.objects = [ObjectEvent(local_id=9, graphics_id=1, x=4, y=5, elevation=0, script=0, flag_id=0,
                                         movement_type=2)]
    assert sim._pace_pair(sim.world, sim.s, "land", False)[0][0] >= 5


def test_pacing_tries_tiles_past_an_object_when_the_near_ones_have_no_pacing_partner():
    """Re-review M-2: the only grass reached without passing the object has no free neighbour (a trainer sees every
    tile next to it); the yard past the object still gives a pair (before, the first pass's boxed tile ended it)."""
    grass = {(x, y): B.MB_TALL_GRASS for x in range(5, 8) for y in range(6)} | {(0, 0): B.MB_TALL_GRASS}
    sim = Sim(make_world(grass, {(4, y): (1, 0) for y in range(5)}), pos=(3, 5), objects=[Obj(9, 4, 5, 0, 1, False)])
    sim.world.map.objects = [ObjectEvent(local_id=9, graphics_id=1, x=4, y=5, elevation=0, script=0, flag_id=0,
                                         movement_type=2)]
    sim._watchers = lambda s, w, objects=None: [{"tiles": {(1, 0), (0, 1)}, "at": [2, 2], "trainer": "Bug Catcher"}]
    pair = sim._pace_pair(sim.world, sim.s, "land", False)
    assert isinstance(pair, list) and pair[0][0] >= 5, pair


def test_the_nearest_other_map_hint_says_when_its_encounter_is_spent_or_not_known():
    sim = _building_sim([{"map": "0.0", "steps": 6, "trainers_on_path": []}], lambda state, confirm: None)
    assert "Town's encounter is already used or does not count yet" in sim.find_encounter("land")["hint"]
    sim = _building_sim([{"map": "0.0", "steps": 6, "trainers_on_path": []}])
    assert "whether Town's encounter is used is not known here" in sim.find_encounter("land")["hint"]


def test_pacing_never_picks_a_battle_trigger_tile_even_as_the_last_grass():
    """Re-review B1: with the trigger tile among the only grass, pacing walked onto it (the goal's exemption) and a
    trainer battle started inside find_encounter."""
    sim = Sim(make_world({(3, 3): B.MB_TALL_GRASS, (4, 3): B.MB_TALL_GRASS}), pos=(0, 0))
    sim._watchers = lambda s, w: [{"tiles": {(4, 3)}, "at": [4, 3], "trainer": "Pkmn Trainer May",
                                   "trigger": {"at": [4, 3], "battle": "trainer"}}]
    pair = sim._pace_pair(sim.world, sim.s, "land", False)
    assert (4, 3) not in pair and pair[0] == (3, 3)
    sim._watchers = lambda s, w: [{"tiles": {(3, 3), (4, 3)}, "at": [4, 3], "trainer": "Pkmn Trainer May",
                                   "trigger": {"at": [4, 3], "battle": "trainer"}}]
    assert sim.find_encounter("land")["status"] == "failed" and sim.walks == []      # no grass left to pace on


def test_heal_passes_on_wild_to_travel_and_lists_its_wild_runs():
    """notes 428, 437: on_wild reaches travel_to only when not the default; its runs and its why-not come back."""
    run = {"species": "Poochyena", "level": 4, "area": "Route 101", "verdict": "area_used"}
    sim, kws = center_sim(), []

    def travel(target, **kw):
        kws.append(kw)
        sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = 0, 5, 3, 5
        return {"status": "done", "reason": "reached", "steps": 7, "legs": [], "wild_runs": [run]}
    sim.travel_to = travel
    r = sim.heal_at_center(on_wild="run")
    assert r["reason"] == "healed" and kws[-1]["on_wild"] == "run" and r["wild_runs"] == [run]
    sim = center_sim()
    sim.travel_to = travel
    r = sim.heal_at_center()
    assert "on_wild" not in kws[-1] and r["reason"] == "healed"
    sim = center_sim()
    sim.travel_to = lambda t, **kw: {"status": "interrupted", "reason": "battle", "steps": 4, "legs": [],
                                     "wild_not_run": "not run: the foe may be shiny (shiny clause: always catchable)"}
    r = sim.heal_at_center(on_wild="run")
    assert r["reason"] == "battle" and "shiny" in r["wild_not_run"] and sim.interacts == []


def test_heal_passes_on_the_still_object_that_blocks_the_way():
    """D-290: travel's no_path blocked_by reaches heal_at_center's result."""
    sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": []}])
    by = [{"local_id": 3, "name": "May", "kind": "trainer", "at": [27, 7], "talk_from": [27, 8], "facing": "up"}]
    sim.travel_to = lambda t, **kw: {"status": "failed", "reason": "no_path", "steps": 0,
                                     "hint": "the way is blocked by May at (27, 7)", "blocked_by": by}
    r = sim.heal_at_center()
    assert r["reason"] == "no_path" and r["blocked_by"] == by


# -- a hack's nurse: a regular's question, or a heal with no question at all
def test_heal_says_yes_to_the_nurses_question_to_a_regular():
    sim = center_sim()
    sim.dialog = ("I'm delighted to see you, A! You want the usual, am I right?", True)
    assert sim.heal_at_center()["reason"] == "healed" and sim.chooses == [0]


def _silent_nurse(before, after):
    sim = center_sim()
    sim.s.party = before
    sim.interact = lambda direction=None: (setattr(sim.s, "party", after), {
        "status": "done", "reason": "closed", "steps": 2, "hint": "We hope to see you again!"})[-1]
    return sim


def test_a_nurse_that_heals_without_asking_counts_only_when_a_hurt_party_is_now_full():
    sim = _silent_nurse([mon(3), mon(0)], [mon(20), mon(20)])
    r = sim.heal_at_center()
    assert (r["status"], r["reason"], r["healed"]) == ("done", "healed", True) and sim.chooses == [] and sim.saves == 1
    slept = NS(**{**vars(mon(20)), "status": 3})
    assert _silent_nurse([slept], [mon(20)]).heal_at_center()["reason"] == "healed"
    for before, after in (([mon(20), mon(20)], [mon(20), mon(20)]),              # healthy already: it proves nothing
                          ([mon(3), mon(0)], [mon(20), mon(19)]), ([mon(3)], [slept]),
                          ([mon(3), mon(0)], [mon(20), {"bad_checksum": True}])):
        sim = _silent_nurse(before, after)
        r = sim.heal_at_center()
        assert (r["status"], r["reason"]) == ("failed", "no_heal_prompt") and sim.saves == 0, r
        assert r["healed"] is (None if before[0].hp == 20 and before == after else False), r     # None: it cannot tell


def test_a_silent_nurse_with_the_party_unread_after_her_is_not_a_heal():
    assert _silent_nurse([mon(3)], []).heal_at_center().get("healed") is not True


def test_a_silent_nurse_whose_heal_only_the_pp_shows_or_nothing_shows():
    """A party at full HP: PP that rose is a heal; with nothing to measure her own words make it unverified, and with no
    words either it is unknown. A member still hurt is a failure whatever she says."""
    def m(hp, pp):
        return NS(**vars(mon(hp)), personality=7, moves=[33, 45, 0, 0], pp=[*pp, 0, 0])

    def run(before, after, said="We hope to see you again!"):
        sim = _silent_nurse([before], [after])
        silent = sim.interact
        sim.interact = lambda direction=None: {**silent(direction), "hint": said}
        r = sim.heal_at_center()
        assert sim.chooses == [], r
        return r, (r["status"], r["reason"], r["healed"] if "healed" in r else "-"), sim.saves
    done = "Your Pokémon have been restored to full health!"
    for said in (done, "We hope to see you again!"):
        assert run(m(20, (3, 40)), m(20, (35, 40)), said)[1:] == (("done", "healed", True), 1)
    r, got, _ = run(m(20, (35, 40)), m(20, (35, 40)), done)
    assert got[:2] == ("done", "healed_unverified") and got[2] is not True, r
    r, got, saves = run(m(20, (35, 40)), m(20, (35, 40)))
    assert got == ("failed", "no_heal_prompt", None) and saves == 0 and "unknown" in r["hint"], r
    assert "no heal happened" not in r["hint"]
    for said in (done, "We hope to see you again!"):
        r, got, saves = run(m(3, (35, 40)), m(3, (35, 40)), said)
        assert got == ("failed", "no_heal_prompt", False) and saves == 0 and "3/20" in r["hint"], r


def _unverified(kind):
    """A heal nothing can prove: her words on a full party, or a slot unread after her yes/no."""
    if kind == "unread":
        sim = center_sim()
        sim.after_choose = lambda: setattr(sim.s, "party", [mon(20), {"bad_checksum": True}])
        return sim
    sim = _silent_nurse([mon(20)], [mon(20)])
    silent = sim.interact
    sim.interact = lambda direction=None: {**silent(direction), "hint": "Your Pokemon are fighting fit!"}
    return sim


@pytest.mark.parametrize("kind", ["full", "unread"])
def test_an_unverified_heal_saves_and_says_how_the_save_went(kind):
    for result, told in (
            ({"status": "done", "reason": "saved", "saved": True}, {"saved": True}),
            ({"status": "failed", "reason": "no_run_battery", "hint": "nothing pressed", "saved": False},
             {"saved": False, "save": {"status": "failed", "reason": "no_run_battery", "hint": "nothing pressed"}}),
            (RuntimeError("boom"),
             {"saved": False, "save": {"status": "failed", "reason": "error", "hint": "RuntimeError: boom"}})):
        sim = _unverified(kind)
        sim.save_result = result
        r = sim.heal_at_center()
        assert (r["status"], r["reason"], sim.saves) == ("done", "healed_unverified", 1), r
        assert {k: r[k] for k in ("saved", "save") if k in r} == told


def test_a_verified_heal_saves_once():
    sim = center_sim()
    r = sim.heal_at_center()
    assert (r["reason"], r["saved"], sim.saves) == ("healed", True, 1) and "save" not in r


def test_a_party_that_reads_shorter_after_a_silent_nurse_is_not_saved():
    sim = _silent_nurse([mon(3), mon(0)], [mon(20)])
    r = sim.heal_at_center()
    assert (r["status"], r["reason"], r["saved"], sim.saves) == ("done", "healed_unverified", False, 0), r
    assert "was not saved; check `team`" in r["hint"] and "healed" not in r and "save" not in r


def test_a_full_party_that_reads_shorter_after_a_silent_nurse_is_not_saved():
    sim = _unverified("full")
    sim.s.party = [mon(20), mon(20)]        # the silent nurse leaves one member
    assert sim.heal_at_center()["saved"] is False and sim.saves == 0


def test_heal_stopped_at_a_prompt_door_says_the_question_and_to_call_heal_again():
    sim, door = center_sim(), _door_sim("Go back to the entrance?", True, needs=())
    sim.travel_to = lambda *a, **k: door.travel_to([8, 1, 5, 5])
    r = sim.heal_at_center()
    assert (r["status"], r["reason"], r["healed"], sim.saves) == ("interrupted", "prompt_door", False, 0), r
    assert "'Go back to the entrance?'" in r["hint"] and "warp leading to map 8.1:" in r["hint"]
    assert "call heal_at_center again" in r["hint"] and "travel_to" not in r["hint"]
    assert r["resume"] == "choose(0) (YES), then call heal_at_center again" and r["door"]["at"] == [1, 0]


def _repel_sim(tmp_path, monkeypatch, party, var=50, table=True):
    """GRASS map whose land table is Rattata Lv2-3 and Pidgey Lv4-6, VAR_REPEL_STEP_COUNT = `var`."""
    import json
    monkeypatch.setattr("pipeline.rom.profile.rom_dir", lambda rom_id: tmp_path / rom_id)
    ext = tmp_path / "rom-x" / "extracted"
    ext.mkdir(parents=True)
    slots = [{"species": i, "species_name": n, "min": lo, "max": hi, "chance": 50}
             for i, n, lo, hi in ((1, "Rattata", 2, 3), (2, "Pidgey", 4, 6))]
    if table:
        (ext / "encounters.json").write_text(json.dumps({"0.0": {"methods": {"land": {"rate": 10, "slots": slots}}}}))
    sim = Sim(make_world(GRASS), party=party)
    sim.profile = NS(rom_id="rom-x", layouts={})
    sim.s.vars = struct.pack("<H", var).rjust(2 * (REPEL_STEPS_VAR - VARS_START + 1), b"\0")
    assert sim.s.var(REPEL_STEPS_VAR) == var
    sim.battle_after = 1
    return sim


def _lv(level, hp=20, egg=False):
    m = mon(hp)
    m.level, m.is_egg = level, egg
    return m


def test_a_repel_nothing_here_can_pass_stops_before_any_press(tmp_path, monkeypatch):
    sim = _repel_sim(tmp_path, monkeypatch, [_lv(10)])
    r = sim.find_encounter("land")
    assert (r["status"], r["reason"]) == ("failed", "repel_blocks") and sim.walks == []
    assert r["repel"] == {"steps_left": 50, "lead_level": 10, "highest": 6, "can_pass": [],
                          "blocked": ["Pidgey Lv4-6", "Rattata Lv2-3"]}
    assert "50 more steps" in r["hint"] and "Lv. 10" in r["hint"]


@pytest.mark.parametrize("level", [5, 6])     # 6: a wild level equal to the lead's passes
def test_a_repel_some_can_pass_walks_and_lists_both(tmp_path, monkeypatch, level):
    sim = _repel_sim(tmp_path, monkeypatch, [_lv(level)])
    r = sim.find_encounter("land")
    assert r["reason"] == "battle" and sim.walks
    assert (r["repel"]["can_pass"], r["repel"]["blocked"]) == (["Pidgey Lv4-6"], ["Rattata Lv2-3"])


@pytest.mark.parametrize("var", [0, 0x8000 | 50])     # no repel; a lure's steps (the top bit)
def test_no_repel_or_a_lure_says_nothing(tmp_path, monkeypatch, var):
    r = _repel_sim(tmp_path, monkeypatch, [_lv(10)], var=var).find_encounter("land")
    assert r["reason"] == "battle" and "repel" not in r


def test_a_repel_with_an_unreadable_table_is_said_and_walks(tmp_path, monkeypatch):
    sim = _repel_sim(tmp_path, monkeypatch, [_lv(10)], table=False)
    r = sim.find_encounter("land")
    assert r["reason"] == "battle" and r["repel"]["steps_left"] == 50 and "could not be read" in r["repel"]["note"]
    assert "can_pass" not in r["repel"]


@pytest.mark.parametrize("party,lead", [([_lv(3, egg=True), _lv(10)], 10),     # an egg never counts
                                        ([_lv(10, hp=0), _lv(3)], 3),         # a fainted lead: the lower level,
                                        ([_lv(3, hp=0), _lv(10)], 3)])        # whichever the engine takes
def test_the_repel_lead_level_skips_an_egg_and_is_never_too_strict_on_a_fainted_lead(tmp_path, monkeypatch, party, lead):
    r = _repel_sim(tmp_path, monkeypatch, party).find_encounter("land")
    assert r["repel"]["lead_level"] == lead
    assert r["reason"] == ("repel_blocks" if lead > 6 else "battle")
