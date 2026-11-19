import copy
from types import SimpleNamespace as NS

from pipeline.exec.field import FieldMixin
from pipeline.state.reader import GameState, Obj
from pipeline.world import behaviors as B
from pipeline.world.mapdata import MapData
from pipeline.world.world import World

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

    def __init__(self, world, pos=(0, 0), key="0.0", objects=(), party=None, surfing=False):
        g, n = key.split(".")
        self.s = GameState(frame=0, mode="overworld", map_group=int(g), map_num=int(n), x=pos[0], y=pos[1],
                           objects=list(objects), party=party if party is not None else [mon(5)])
        self.world = world
        self.surfing = surfing
        self.walks, self.interacts, self.chooses, self.travels, self.advances = [], [], [], [], 0
        self.battle_after = None      # battle on the n-th walk
        self.dialog = ("", False)
        self.after_choose = lambda: None

    def _state(self):
        return copy.deepcopy(self.s)

    @property
    def world_cache(self):
        return NS(get=lambda c, p, r, s: self.world)

    def _is_surfing(self, state):
        return self.surfing

    def _nav(self):
        return NS(places=PLACES)

    def walk_to(self, x, y, *, avoid_grass=True, max_steps=200, swim=False, fight_trainers=False):
        self.walks.append((x, y, avoid_grass, swim))
        if self.battle_after is not None and len(self.walks) >= self.battle_after:
            self.s.mode = "battle"
            return {"status": "interrupted", "reason": "battle", "steps": 1}
        self.s.x, self.s.y = x, y
        return {"status": "done", "reason": "reached", "steps": 3}

    def travel_to(self, target, fight_trainers=False):
        self.travels.append(target)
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


def test_battle_intro_script_lock_is_a_battle():
    sim = Sim(make_world(GRASS))
    sim.walk_to = lambda x, y, **k: {"status": "interrupted", "reason": "script_lock", "steps": 2}

    def later(st, frames=120):
        sim.s.mode = "battle"
        return sim._state()
    sim._await_battle = later
    r = sim.find_encounter("land")
    assert r["status"] == "done" and r["reason"] == "battle"


def test_land_cave_tiles_count():
    sim = Sim(make_world({(2, 2): B.MB_CAVE, (3, 2): B.MB_CAVE}))
    sim.battle_after = 1
    assert sim.find_encounter("land")["reason"] == "battle"


def test_land_without_encounter_tiles_fails():
    r = Sim(make_world()).find_encounter("land")
    assert r["status"] == "failed" and r["reason"] == "no_encounter_tiles"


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


def test_land_grass_behind_a_cleared_flag_is_reachable():
    flag = {"from": "0.0:0", "to": "0.0:1", "kind": "gate", "gate": "flag_clear:9", "at": [2, 3], "map": "0.0"}
    sim = _graph_sim([flag], flags=bytes([0, 2]))      # flag 9 set: the blocker is gone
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
    sim.s.mode = "dialogue"
    assert sim.find_encounter("land")["reason"] == "not_in_overworld"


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


def test_heal_fails_when_the_party_is_still_hurt_after_the_nurse():
    sim = center_sim()
    sim.after_choose = lambda: None
    r = sim.heal_at_center()
    assert r["status"] == "failed" and r["reason"] == "not_healed" and "healed" not in r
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
    assert "healed" not in r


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
    sim.travel_to = lambda t, fight_trainers=False: {"status": "interrupted", "reason": "battle", "steps": 4, "legs": []}
    r = sim.heal_at_center()
    assert r["status"] == "interrupted" and r["reason"] == "battle" and sim.interacts == []


def test_heal_nurse_must_be_where_the_extract_says():
    sim = center_sim(key=CENTER, pos=(3, 4))
    sim.s.objects = [Obj(1, 5, 2, 0, 0, False)]
    r = sim.heal_at_center()
    assert r["reason"] == "nurse_not_found" and sim.interacts == []


def test_heal_without_counter_stands_next_to_the_nurse():
    sim = Sim(make_world(), key=CENTER, pos=(3, 5), objects=[Obj(1, 3, 2, 0, 0, False)])
    sim.dialog = ("Shall I restore your Pokemon?", True)
    sim.after_choose = lambda: setattr(sim.s, "party", [mon(20)])
    r = sim.heal_at_center()
    assert r["reason"] == "healed" and sim.walks == [(3, 3, True, False)] and sim.interacts == ["up"]
