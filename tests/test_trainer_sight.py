"""walk_to and trainer sight lines (tides-03: a hurt party walked into two trainers on Route 102)."""
import pytest

from pipeline.exec.executor import LAND_WAIT
from pipeline.exec.navigator import sight_tiles
from pipeline.nuzlocke.rules import Rules
from pipeline.state.reader import Obj
from pipeline.world.mapdata import ObjectEvent
from pipeline.world.rom_image import RomImage
from tests.test_executor import H, W, Sim, make, make_world, mon

SCRIPT = 0x08000000
ROM = RomImage.from_bytes(bytes([0x5C, 0x00, 0x3E, 0x01]) + bytes(60))     # trainerbattle 0, trainer 318
FACE_DOWN, LOOK_AROUND = 8, 1


def trainer(x, y, movement=FACE_DOWN, rng=3):
    return ObjectEvent(local_id=1, graphics_id=0, x=x, y=y, elevation=0, script=SCRIPT, flag_id=0,
                       movement_type=movement, trainer_type=1, trainer_range=rng)


TRAINER_BASE = 0x600        # not the vanilla 0x500: the base comes from the profile (GameState.trainer_flags_start)


def setup(world, t, pos=(0, 2), flags=b"", rom=None):
    world.map.objects = [t]
    sim = Sim(world, pos=pos)
    sim.s.objects = [Obj(1, t.x, t.y, 0, 0, False)]
    sim.s.flags = flags
    sim.s.trainer_flags_start = TRAINER_BASE
    ex = make(sim)
    ex.rom = rom
    return sim, ex


def corridor():
    """Only row 2 is open, plus the trainer's own tile (4, 1) looking down onto it."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2 and (x, y) != (4, 1)}
    return make_world(cells=cells)


def test_goes_around_a_sight_line_when_it_can():
    sim, ex = setup(make_world(), trainer(4, 0))
    r = ex.walk_to(7, 2, detour_limit=None)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2)
    assert r["trainers"] == {"avoided": True, "on_path": [], "detour_steps": 4, "short_way": ["a trainer"]}


def test_stops_before_the_first_seen_tile_when_there_is_no_way_round():
    sim, ex = setup(corridor(), trainer(4, 1))
    r = ex.walk_to(7, 2)
    assert r["status"] == "interrupted" and r["reason"] == "trainer_ahead"
    assert (sim.s.x, sim.s.y) == (3, 2) and r["steps"] == 3
    assert "fight_trainers=True" in r["hint"] and "(4, 1)" in r["hint"] and "A 10/20" in r["hint"]
    assert r["trainers"]["avoided"] is False and r["trainers"]["on_path"][0]["at"] == [4, 1]


def test_trainer_ahead_on_grass_waits_for_a_battle_the_last_step_started():
    """tides-04 e000848: trainer_ahead on a grass tile, then the wild battle the last step had started."""
    from pipeline.world import behaviors as B
    from tests.test_executor import _landing_battle
    world = make_world(behaviours={(3, 2): B.MB_TALL_GRASS},
                       cells={(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2 and (x, y) != (4, 1)})
    sim, ex = setup(world, trainer(4, 1))
    sim.hook = _landing_battle((3, 2))
    r = ex.walk_to(7, 2, avoid_grass=False)
    assert r["status"] == "interrupted" and r["reason"] == "battle" and r["steps"] == 3
    assert r["state_summary"]["mode"] == "battle" and "trainer_ahead" in r["hint"]


def test_trainer_ahead_off_grass_adds_no_wait():
    sim, ex = setup(corridor(), trainer(4, 1))
    assert ex.walk_to(7, 2)["reason"] == "trainer_ahead" and sim.advances == LAND_WAIT * len(sim.presses)


def test_fight_trainers_walks_on():
    sim, ex = setup(corridor(), trainer(4, 1))
    r = ex.walk_to(7, 2, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2)
    assert r["trainers"]["avoided"] is False


def test_beaten_trainer_is_ignored():
    flags = bytearray(400)
    n = TRAINER_BASE + 318
    flags[n // 8] |= 1 << (n % 8)
    sim, ex = setup(corridor(), trainer(4, 1), flags=bytes(flags), rom=ROM)
    r = ex.walk_to(7, 2)
    assert r["status"] == "done" and "trainers" not in r
    sim, ex = setup(corridor(), trainer(4, 1), flags=bytes(flags), rom=ROM)
    sim.s.trainer_flags_start = None                    # no base in the profile: not known beaten, never guessed
    assert ex.walk_to(7, 2)["reason"] == "trainer_ahead"


def test_unreadable_flags_count_as_unbeaten():
    sim, ex = setup(corridor(), trainer(4, 1), flags=b"", rom=ROM)
    assert ex.walk_to(7, 2)["reason"] == "trainer_ahead"


def test_a_turning_trainer_sees_four_ways():
    w = make_world()
    assert sight_tiles(w, 4, 2, 1, FACE_DOWN, 2) == {(4, 3), (4, 4)}
    assert sight_tiles(w, 4, 2, 1, LOOK_AROUND, 2) == {(4, 3), (4, 4), (4, 1), (4, 0), (3, 2), (2, 2), (5, 2), (6, 2)}


def test_sight_stops_at_a_solid_tile():
    w = make_world(cells={(4, 2): (1, 0)})
    assert sight_tiles(w, 4, 0, 1, FACE_DOWN, 3) == {(4, 1)}


def test_a_two_way_turner_sees_only_its_two_ways():
    """tides-04: Lass Tiana (FACE_DOWN_AND_RIGHT 0x12, Route 102 (8, 7)) never saw the player stand on (8, 6) above her;
    Lady Cindy (FACE_UP_AND_RIGHT 0x10) and Bug Catcher James (FACE_DOWN_UP_AND_RIGHT 0x14) turn only their ways."""
    w = make_world()
    assert sight_tiles(w, 4, 2, 1, 0x12, 2) == {(4, 3), (4, 4), (5, 2), (6, 2)}
    assert sight_tiles(w, 4, 2, 1, 0x10, 2) == {(4, 1), (4, 0), (5, 2), (6, 2)}
    assert sight_tiles(w, 4, 2, 1, 0x14, 2) == {(4, 3), (4, 4), (4, 1), (4, 0), (5, 2), (6, 2)}
    assert sight_tiles(w, 4, 2, 1, 0x0D, 1) == {(4, 3), (4, 1)}             # FACE_DOWN_AND_UP
    assert sight_tiles(w, 4, 2, 1, 0x17, 1) == {(4, 3), (4, 1), (3, 2), (5, 2)}  # ROTATE: all four
    assert sight_tiles(w, 4, 2, 2, 0x12, 1) == {(4, 3), (4, 1), (3, 2), (5, 2)}  # sees all ways whatever it faces


def test_sight_stops_at_an_elevation_mismatch():
    """GetCollisionFlagsAtCoords: a tile of another elevation (not 0/15) blocks the trainer's line, the player's tile too."""
    w = make_world(cells={(x, y): (0, 3) for x in range(W) for y in range(H)} | {(4, 2): (0, 4), (4, 4): (0, 15)})
    assert sight_tiles(w, 4, 0, 1, FACE_DOWN, 4, 3) == {(4, 1)}
    w = make_world(cells={(x, y): (0, 3) for x in range(W) for y in range(H)} | {(4, 2): (0, 0), (4, 3): (0, 15)})
    assert sight_tiles(w, 4, 0, 1, FACE_DOWN, 4, 3) == {(4, 1), (4, 2), (4, 3), (4, 4)}


# -- double battles (tides-04: travel_to(fight_trainers=True) walked into Twins Gina & Mia on Route 104)
TWINS = {318: {"id": 318, "class_name": "Twins", "name": "Gina & Mia", "double": True, "party": []}}


def two_rows():
    """Rows 2 and 4 are open, joined at both ends; the trainer at (4, 1) sees 1 tile down, onto row 2 only."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H)
             if y not in (2, 4) and (x, y) != (4, 1) and not (x in (0, 7) and y == 3)}
    return make_world(cells=cells)


def test_double_trainer_fought_when_supported():
    """D-156: a doubleBattle trainer on the only way stops like any trainer (double: true), then is fought."""
    sim, ex = setup(corridor(), trainer(4, 1), rom=ROM)
    sim.s.party.append(mon(10))
    ex._trainers = TWINS
    r = ex.walk_to(7, 2)
    assert r["status"] == "interrupted" and r["reason"] == "trainer_ahead" and r["double"] is True
    assert (sim.s.x, sim.s.y) == (3, 2) and "double battle" in r["hint"]
    assert 'battle_turn({"orders": [...]})' in r["hint"] and "fight_trainers=True" in r["hint"]
    assert "GetMonsStateToDoubles" not in r["hint"] and r["trainers"]["on_path"][0]["double"] is True
    r = ex.walk_to(7, 2, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2)


def test_a_two_trainer_tile_stops_without_fight_and_is_crossed_with_it():
    """D-179: a tile two unbeaten trainers see at once starts one battle against both; the stop names both."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2 and (x, y) not in ((4, 1), (4, 3))}
    world = make_world(cells=cells)
    world.map.objects = [trainer(4, 1), ObjectEvent(local_id=2, graphics_id=0, x=4, y=3, elevation=0, script=SCRIPT,
                                                    flag_id=0, movement_type=7, trainer_type=1, trainer_range=3)]
    sim = Sim(world, pos=(0, 2))
    sim.s.objects = [Obj(1, 4, 1, 0, 0, False), Obj(2, 4, 3, 0, 0, False)]
    r = make(sim).walk_to(7, 2)
    assert r["status"] == "interrupted" and r["reason"] == "trainer_ahead" and (sim.s.x, sim.s.y) == (3, 2)
    assert r["double"] is True and r["two_trainers"] is True and len(r["trainers"]["on_path"]) == 2
    assert "one double battle against both" in r["hint"] and "fight_trainers=True" in r["hint"]
    assert "party_order cannot run between them" in r["hint"]      # note 370: a turner makes it two in a row
    # the same party data and one-usable warning as the one-trainer stop (review of D-179)
    assert "party: A 10/20" in r["hint"] and "GetMonsStateToDoubles" in r["hint"]
    assert "one after the other" in r["hint"]
    r = make(sim).walk_to(7, 2, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2)
    sim = Sim(world, pos=(0, 2), party=(10, 10))
    sim.s.objects = [Obj(1, 4, 1, 0, 0, False), Obj(2, 4, 3, 0, 0, False)]
    r = make(sim).walk_to(7, 2)
    assert r["two_trainers"] is True and "GetMonsStateToDoubles" not in r["hint"]


def test_fight_trainers_crosses_a_two_trainer_tile_only_when_no_other_way_exists():
    """Review of D-179: the short way crosses a tile two trainers see, a longer one passes one trainer alone; with
    fight_trainers the walk takes the longer one (a double battle the player never answered for is not walked into)."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H)
             if y not in (2, 4) and (x, y) not in ((4, 1), (4, 3), (2, 5), (0, 3), (7, 3))}
    world = make_world(cells=cells)
    world.map.objects = [trainer(4, 1, rng=1),
                         ObjectEvent(local_id=2, graphics_id=0, x=4, y=3, elevation=0, script=SCRIPT, flag_id=0,
                                     movement_type=7, trainer_type=1, trainer_range=1),
                         ObjectEvent(local_id=3, graphics_id=0, x=2, y=5, elevation=0, script=SCRIPT, flag_id=0,
                                     movement_type=7, trainer_type=1, trainer_range=1)]
    sim = Sim(world, pos=(0, 2))
    sim.s.objects = [Obj(1, 4, 1, 0, 0, False), Obj(2, 4, 3, 0, 0, False), Obj(3, 2, 5, 0, 0, False)]
    r = make(sim).walk_to(7, 2, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2)
    assert [t["at"] for t in r["trainers"]["on_path"]] == [[2, 5]]


def test_one_living_pokemon_double_hint():
    """D-152: one usable Pokémon is a warning in the hint, never a wall (expansion 1.9.3 GetMonsStateToDoubles)."""
    sim, ex = setup(corridor(), trainer(4, 1), rom=ROM)
    sim.s.party.append(mon(0))          # a fainted second member: one usable
    ex._trainers = TWINS
    r = ex.walk_to(7, 2)
    assert r["reason"] == "trainer_ahead" and r["double"] is True and "two_trainers" not in r
    assert "GetMonsStateToDoubles" in r["hint"] and "Seaglass" not in r["hint"]
    assert ex.walk_to(7, 2, fight_trainers=True)["status"] == "done"


def test_a_double_trainer_is_fought_on_the_short_way_when_fighting():
    """Audit r1 #14: fight_trainers takes the short way, fighting who sees it (a double trainer is no wall, D-156)."""
    sim, ex = setup(two_rows(), trainer(4, 1, rng=1), rom=ROM)
    ex._trainers = TWINS
    r = ex.walk_to(7, 2, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2) and r["steps"] == 7
    assert r["trainers"]["avoided"] is False


def test_a_single_trainer_is_fought_through_as_before():
    sim, ex = setup(corridor(), trainer(4, 1), rom=ROM)
    ex._trainers = {318: {**TWINS[318], "double": False}}
    r = ex.walk_to(7, 2, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2) and "double" not in r


def test_a_tile_two_trainers_see_is_a_wall_only_without_fight():
    from pipeline.exec.navigator import double_walls
    a, b = {"tiles": {(1, 1), (2, 2)}}, {"tiles": {(2, 2), (3, 3)}}
    assert double_walls([a, b], False) == {(2, 2)}
    assert double_walls([a, {**b, "double": True}], False) == {(2, 2)}     # a doubleBattle trainer alone: no wall (D-156)
    assert double_walls([a, b], True) == set()      # D-179: fight_trainers crosses it


def test_twins_gina_and_mia_on_route_104_are_double():
    import json

    from pipeline import paths
    rows = json.loads((paths.rom_dir("seaglass-3.0-b9f4d332") / "extracted" / "trainers.json").read_text())
    assert any(t["name"] == "Gina & Mia" and "0.19" in t["maps"] and t["double"] for t in rows)


# -- a long detour is shown before it is walked (audit r1 #14, r6 #9, items 197, 290)
def detour_world(extra=()):
    """Row 1 from (0,1) to (6,1) is the 6-step short way, (3,1) seen by a trainer at (3,0); row 5 with the columns
    x=0 and x=6 is the 14-step way around."""
    open_ = {(x, 1) for x in range(7)} | {(x, 5) for x in range(7)} | {(x, y) for x in (0, 6) for y in range(1, 6)}
    open_ |= {(3, 0)} | set(extra)
    return make_world(cells={(x, y): (1, 0) for x in range(W) for y in range(H) if (x, y) not in open_})


def test_a_long_detour_stops_before_any_press_and_names_the_short_way():
    sim, ex = setup(detour_world(), trainer(3, 0, rng=1), pos=(0, 1))
    r = ex.walk_to(6, 1)
    assert r["status"] == "interrupted" and r["reason"] == "trainer_ahead" and r["detour"] is True
    assert sim.presses == [] and r["steps"] == 0
    assert r["trainers"]["detour_steps"] == 8 and len(r["trainers"]["short_way"]) == 1
    assert "fight_trainers=True" in r["hint"] and "detour_limit=None" in r["hint"] and "14 steps" in r["hint"]


def test_detour_limit_none_walks_around_and_reports_the_detour():
    sim, ex = setup(detour_world(), trainer(3, 0, rng=1), pos=(0, 1))
    r = ex.walk_to(6, 1, detour_limit=None)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (6, 1) and r["steps"] == 14
    assert r["trainers"]["detour_steps"] == 8 and r["trainers"]["avoided"] is True


def test_fight_trainers_takes_the_short_way():
    sim, ex = setup(detour_world(), trainer(3, 0, rng=1), pos=(0, 1))
    r = ex.walk_to(6, 1, fight_trainers=True)
    assert r["status"] == "done" and r["steps"] == 6 and "detour_steps" not in r["trainers"]


def test_a_replan_after_a_bump_never_stops_for_a_detour():
    """Review Focus 6: the first plan's 2-step detour (row 2) is within the limit; a bump at (2,1) leaves only the long
    way around, and the replan walks it without a stop."""
    world = detour_world(extra={(2, 2), (3, 2), (4, 2)})
    sim, ex = setup(world, trainer(3, 0, rng=1), pos=(0, 1))
    sim.walls = {(2, 2)}
    r = ex.walk_to(6, 1)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (6, 1)
    assert r["trainers"]["avoided"] is True and "detour_steps" not in r["trainers"]     # the first plan's 2 no longer holds


def test_a_detour_names_only_the_trainers_it_avoids_and_the_ones_it_still_passes():
    """Task 17 review: a trainer on both ways is not in short_way, and the hint says the way around still meets him."""
    world = detour_world(extra={(6, 0)})
    a, b = trainer(3, 0, rng=1), trainer(6, 0, rng=1)
    b.local_id = 2
    world.map.objects = [a, b]
    sim = Sim(world, pos=(0, 1))
    sim.s.objects = [Obj(1, 3, 0, 0, 0, False), Obj(2, 6, 0, 0, 0, False)]
    sim.s.flags = b""
    ex = make(sim)
    ex.rom = None
    r = ex.walk_to(6, 1)
    assert r["reason"] == "trainer_ahead" and r["detour"] is True and sim.presses == []
    assert r["trainers"]["short_way"] == ["a trainer"] and [w["at"] for w in r["trainers"]["on_path"]] == [[6, 0]]
    assert "at (3, 0) would see you" in r["hint"] and "still passes a trainer at (6, 0)" in r["hint"]


def test_trainer_ahead_shows_its_held_items_and_bag():
    """Audit r6 #1: the stop shows what trainers.json knows: the trainer's bag and each Pokemon's held item."""
    sim, ex = setup(corridor(), trainer(4, 1), rom=ROM)
    ex._trainers = {318: {"id": 318, "class_name": "Hiker", "name": "Ed", "double": False,
                          "items": [{"item": 30, "item_name": "Hyper Potion"}],
                          "party": [{"species_name": "Vigoroth", "level": 23, "item_name": "Sitrus Berry"},
                                    {"species_name": "Geodude", "level": 21, "item_name": None}]}}
    seen = ex.walk_to(7, 2)["trainers"]["on_path"][0]
    assert seen["items"] == ["Hyper Potion"]
    r = ex.walk_to(7, 2)
    seen = r["trainers"]["on_path"][0]
    assert seen["items"] == ["Hyper Potion"]
    assert seen["team"] == ["Vigoroth Lv23 @ Sitrus Berry", "Geodude Lv21"]
    assert "Hiker Ed (Vigoroth Lv23 @ Sitrus Berry, Geodude Lv21)" in r["hint"]
    ex.run_rules = lambda: Rules()
    assert ex.walk_to(7, 2)["trainers"]["on_path"][0] == seen
    ex.run_rules = lambda: Rules(trainer_items=False)      # the run's trainers use none; held items stay
    none = ex.walk_to(7, 2)["trainers"]["on_path"][0]
    assert none.pop("items") == [] and "no bag items" in none.pop("items_note")
    assert none == {k: v for k, v in seen.items() if k != "items"}


# -- arrivals: the next map's trainers (Task 21, items 238-240)
from pipeline.world import behaviors as B  # noqa: E402
from pipeline.world.mapdata import Connection, Warp  # noqa: E402


def next_map(t):
    """Map 1.5: its warp 0 lands on (4, 4); trainer template `t`."""
    dst = make_world(warps=[Warp(4, 4, 0, 0, 0, 0)])
    dst.map.objects = [t]
    return dst


def warp_setup(t, flags=b"", rom=None):
    sim = Sim(make_world(warps=[Warp(2, 0, 0, 0, 1, 5)]))
    sim.s.flags = flags
    sim.s.trainer_flags_start = TRAINER_BASE
    ex = make(sim)
    ex.rom = rom
    ex._map_world = lambda key: {"1.5": next_map(t)}[key]

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (2, 0):
            sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = 1, 5, 4, 4
        return True
    sim.hook = hook
    return sim, ex


def test_a_warp_onto_a_tile_a_next_map_trainer_sees_stops_before_the_warp_press():
    sim, ex = warp_setup(trainer(4, 1))
    r = ex.walk_to(2, 0)
    assert (r["status"], r["reason"]) == ("interrupted", "trainer_ahead")
    assert sim.presses == ["Right"] and (sim.s.map_num, sim.s.x) == (0, 1)
    assert r["arrival"] == {"map": "1.5", "at": [4, 4]}
    assert r["trainers"]["on_path"][0]["at"] == [4, 1] and r["trainers"]["on_path"][0]["map"] == "1.5"
    assert "next map 1.5" in r["hint"] and "at or next to the arrival tile (4, 4)" in r["hint"]
    assert "fight_trainers=True" in r["hint"] and "beaten unknown" in r["hint"]


@pytest.mark.parametrize("watchers,two", [
    ([{"trainer": "Twins Amy & Liv", "at": [4, 1], "tiles": {(4, 4)}, "double": True}], False),
    ([{"trainer": "Hiker A", "at": [4, 1], "tiles": {(4, 4)}}, {"trainer": "Hiker B", "at": [3, 4], "tiles": {(4, 4)}}],
     True)])
def test_an_arrival_into_a_double_battle_says_so_as_the_current_map_stop_does(watchers, two):
    """Review of 8b42894: a double trainer (or two trainers) at the arrival was not said to start a double battle."""
    sim, ex = warp_setup(trainer(7, 1))
    dst = next_map(trainer(7, 1))
    ex._map_world = lambda key: dst
    ex._watchers = lambda s, w, objs=None: watchers if w is dst else []
    r = ex.walk_to(2, 0)
    assert r["reason"] == "trainer_ahead" and r["double"] is True and r.get("two_trainers", False) is two
    assert "fewer than two usable" in r["hint"] and "next map 1.5" in r["hint"]
    assert ("starts one double battle against both" if two else "This starts a double battle") in r["hint"]


def test_fight_trainers_takes_the_warp_into_a_watched_arrival():
    sim, ex = warp_setup(trainer(4, 1))
    r = ex.walk_to(2, 0, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.map_num, sim.s.x, sim.s.y) == (5, 4, 4)


def test_a_trainer_that_sees_only_a_tile_next_to_the_arrival_stops_the_walk():
    sim, ex = warp_setup(trainer(5, 1))         # sees (5, 2)..(5, 4): (5, 4) is next to the arrival (4, 4)
    assert ex.walk_to(2, 0)["reason"] == "trainer_ahead" and sim.presses == ["Right"]


def test_a_next_map_trainer_who_sees_neither_the_arrival_nor_its_ring_lets_the_warp_go():
    sim, ex = warp_setup(trainer(7, 1))
    assert ex.walk_to(2, 0)["status"] == "done" and sim.s.map_num == 5


def test_a_beaten_next_map_trainer_lets_the_warp_go():
    flags = bytearray(400)
    n = TRAINER_BASE + 318
    flags[n // 8] |= 1 << (n % 8)
    sim, ex = warp_setup(trainer(4, 1), flags=bytes(flags), rom=ROM)
    assert ex.walk_to(2, 0)["status"] == "done" and sim.s.map_num == 5


def test_a_step_off_the_map_edge_into_a_seen_tile_stops_with_nothing_pressed():
    world = make_world()
    world.map.connections, world.connection_sides = [Connection("south", 0, 1, 5)], {"south"}
    sim = Sim(world, pos=(3, H - 1), facing="down")
    ex = make(sim)
    dst = make_world()
    dst.map.objects = [trainer(3, 3, movement=LOOK_AROUND)]       # sees (3, 0)..(3, 2): the arrival is (3, 0)
    ex._map_world = lambda key: {"1.5": dst}[key]
    r = ex.step("down")
    assert (r["reason"], sim.presses) == ("trainer_ahead", [])
    assert r["arrival"] == {"map": "1.5", "at": [3, 0]} and r["trainers"]["on_path"][0]["at"] == [3, 3]
    r = ex.walk_to(3, H)                          # walk_to's goal past the edge: the same check
    assert (r["reason"], sim.presses) == ("trainer_ahead", [])


def test_a_hole_with_no_warp_event_is_walked_onto_only_as_the_goal():
    cells = {(x, 1): (1, 0) for x in range(W)}
    sim = Sim(make_world(behaviours={(2, 0): B.MB_CRACKED_FLOOR_HOLE}, cells=cells), walls=set(cells))
    ex = make(sim)
    assert ex.step("right", 2)["reason"] == "warp_ahead" and sim.presses == ["Right"]
    assert ex.walk_to(2, 0)["status"] == "done" and (sim.s.x, sim.s.y) == (2, 0)


def test_step_stops_before_a_hole_that_is_its_last_tile():
    """Review of 8b42894: the goal's exemption is walk_to's (the player names the tile); step counts presses."""
    cells = {(x, 1): (1, 0) for x in range(W)}
    sim = Sim(make_world(behaviours={(1, 0): B.MB_CRACKED_FLOOR_HOLE}, cells=cells), walls=set(cells))
    ex = make(sim)
    r = ex.step("right")
    assert (r["reason"], sim.presses) == ("warp_ahead", []) and "walk_to(1, 0)" in r["hint"]


def test_a_walk_never_plans_through_a_hole():
    """Fix round 6 review: a hole drops you (field_tasks.c CrackedFloorPerStepCallback); a way through one is a wall."""
    cells = {(x, 1): (1, 0) for x in range(W)}
    sim = Sim(make_world(behaviours={(2, 0): B.MB_CRACKED_FLOOR_HOLE}, cells=cells), walls=set(cells))
    r = make(sim).walk_to(4, 0)
    assert (r["status"], r["reason"]) == ("failed", "unreachable") and sim.presses == []
    assert B.HOLE_HINT in r["hint"]


def test_a_walk_goes_around_a_hole():
    sim = Sim(make_world(behaviours={(2, 0): B.MB_CRACKED_FLOOR_HOLE}))
    r = make(sim).walk_to(4, 0)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (4, 0) and "Down" in sim.presses     # by row 1


def test_a_dialogue_stop_after_a_warp_says_the_map_changed():
    sim = Sim(make_world(warps=[Warp(2, 0, 0, 0, 1, 5)]))

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (2, 0):
            sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = 1, 5, 4, 4
            sim.s.mode, sim.s.text = "dialogue", "Hey!"
        return True
    sim.hook = hook
    r = make(sim).walk_to(2, 0)
    assert r["reason"] == "dialogue" and "the map changed to 1.5; the walk stopped at (4, 4)" in r["hint"]
    assert "on its way to" not in r["hint"]


def test_a_warp_event_on_plain_floor_is_a_landing_point_no_arrival_stop_and_no_detour():
    """Live fault (Lavaridge Gym): a warp event on behaviour 0x00 is only where the other floor's hole lands. The engine
    takes no warp there (IsWarpMetatileBehavior), so no trainer_ahead for the 'next map' and no warp-did-not-trigger."""
    sim = Sim(make_world(behaviours={(2, 0): B.MB_NORMAL}, warps=[Warp(2, 0, 0, 0, 1, 5)]))
    sim.s.flags = b""
    ex = make(sim)
    ex._map_world = lambda key: {"1.5": next_map(trainer(4, 1))}[key]
    r = ex.walk_to(2, 0)
    assert (r["status"], r["reason"], r["steps"]) == ("done", "reached", 2) and "hint" not in r
    r = ex.walk_to(4, 0)                    # straight over it: not walked around as a warp
    assert r["status"] == "done" and sim.presses == ["Right"] * 4
    assert ex.step("left", 2)["reason"] == "stepped"


# -- follow-up batch, round 5: what really stands in a trainer's line, and trainers that walk
def npc(local_id, x, y, movement):
    return ObjectEvent(local_id=local_id, graphics_id=0, x=x, y=y, elevation=0, script=0, flag_id=0,
                       movement_type=movement)


def test_sight_stops_at_a_blocking_tile():
    w = make_world()
    assert sight_tiles(w, 4, 0, 1, FACE_DOWN, 3, blockers={(4, 2)}) == {(4, 1)}


def test_a_still_object_in_the_line_blocks_sight_a_moving_or_absent_one_does_not():
    """Item 11 (round 4 N2): an object between a trainer and the tile blocks its sight (trainer_see.c
    CheckPathBetweenTrainerAndPlayer: the object collision). Only a known, present, never-moving object removes tiles."""
    for movement, live, seen in ((FACE_DOWN, True, {(4, 1)}), (2, True, {(4, 1), (4, 2), (4, 3)}),
                                 (FACE_DOWN, False, {(4, 1), (4, 2), (4, 3)})):
        sim, ex = setup(make_world(), trainer(4, 0))
        sim.world.map.objects.append(npc(2, 4, 2, movement))
        sim.s.objects += [Obj(2, 4, 2, 0, 0, False)] if live else []
        (w,) = [w for w in ex._watchers(sim.s, sim.world)]
        assert w["tiles"] == seen, (movement, live)


def test_a_walking_trainer_sees_from_every_tile_of_its_range():
    """Items 1-2 (live B): a walking trainer (sMovementTypeHasRange) seen off its ROM spot; it sees from any tile of its
    movement range (template +10: X bits 0-3, Y bits 4-7; a 0 range counts as 1, as InitObjectEventStateFromTemplate)."""
    t = trainer(4, 0, movement=0x1B, rng=1)          # MOVEMENT_TYPE_WALK_LEFT_AND_RIGHT
    t.range_x = 2
    sim, ex = setup(make_world(), t)
    (w,) = ex._watchers(sim.s, sim.world)
    assert {(2, 1), (6, 1), (4, 2), (1, 0), (7, 0)} <= w["tiles"] and (4, 3) not in w["tiles"]
    sim, ex = setup(make_world(), trainer(4, 0, movement=FACE_DOWN, rng=1))
    assert ex._watchers(sim.s, sim.world)[0]["tiles"] == {(4, 1)}


def test_the_walk_rereads_trainers_after_each_press():
    """Item 1: a trainer that moved during the walk (here: after the first press) is judged where it stands now."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2 and (x, y) not in ((2, 1), (6, 1))}
    world = make_world(cells=cells)
    world.map.objects = [trainer(2, 1, rng=1)]
    sim = Sim(world, pos=(3, 2))
    sim.s.objects = [Obj(1, 2, 1, 0, 0, False)]

    def hook(sim, key):
        sim.step(key)
        sim.s.objects = [Obj(1, 6, 1, 0, 0, False)]      # it walked on: now above the way ahead
        return True
    sim.hook = hook
    r = make(sim).walk_to(7, 2)
    assert (r["status"], r["reason"]) == ("interrupted", "trainer_ahead") and (sim.s.x, sim.s.y) == (5, 2), r
    assert "(6, 1)" in r["hint"]


def test_a_single_trainer_stop_names_a_two_trainer_tile_further_on():
    """Item 2 (live B, Route 103): the stop named one trainer; walking on with fight_trainers=True met two at once."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2 and (x, y) not in ((2, 1), (5, 1), (5, 3))}
    world = make_world(cells=cells)
    world.map.objects = [trainer(2, 1, rng=1),
                         ObjectEvent(local_id=2, graphics_id=0, x=5, y=1, elevation=0, script=SCRIPT, flag_id=0,
                                     movement_type=FACE_DOWN, trainer_type=1, trainer_range=1),
                         ObjectEvent(local_id=3, graphics_id=0, x=5, y=3, elevation=0, script=SCRIPT, flag_id=0,
                                     movement_type=7, trainer_type=1, trainer_range=1)]
    sim = Sim(world, pos=(0, 2), party=(10, 10))
    sim.s.objects = [Obj(1, 2, 1, 0, 0, False), Obj(2, 5, 1, 0, 0, False), Obj(3, 5, 3, 0, 0, False)]
    r = make(sim).walk_to(7, 2)
    assert (r["reason"], (sim.s.x, sim.s.y)) == ("trainer_ahead", (1, 2)) and r["two_trainers"] is True, r
    assert "(5, 2)" in r["hint"] and "(5, 1)" in r["hint"] and "(5, 3)" in r["hint"]


def test_a_map_aheads_templates_never_block_sight():
    """Re-review I-1: a map ahead's objects are ROM templates (present when the hide flag is unread): their presence and
    place are unknown, so a still NPC template in a trainer's line keeps the whole line."""
    from pipeline.exec.travel import _template_objs
    sim, ex = setup(make_world(), trainer(4, 0), flags=b"")
    blocker = npc(2, 4, 2, FACE_DOWN)
    blocker.flag_id = 0x500
    sim.world.map.objects.append(blocker)
    (w,) = ex._watchers(sim.s, sim.world, _template_objs(sim.s, sim.world))
    assert {(4, 1), (4, 2), (4, 3)} <= w["tiles"]


def test_an_object_blocks_only_on_a_compatible_elevation():
    """Re-review M-1: trainer_see.c blocks the line at an object only when AreElevationsCompatible (0 matches any);
    an object on another elevation (a bridge above) or of unknown elevation never removes a tile."""
    for elev, blocked in ((3, True), (0, True), (4, False), (None, False)):
        sim, ex = setup(make_world(), trainer(4, 0))
        sim.world.map.objects.append(npc(2, 4, 2, FACE_DOWN))
        sim.s.objects = [Obj(1, 4, 0, 3, 0, False), Obj(2, 4, 2, elev, 0, False)]
        (w,) = ex._watchers(sim.s, sim.world)
        assert ((4, 3) not in w["tiles"]) is blocked, elev


def test_two_in_a_row_hint_on_two_trainer_stops_only():
    """Note 370: a turner may face away, so the pair comes as two battles with no turn on the field between; the
    two-trainer stop and the fight_trainers-way note say so, a single trainer's stop does not."""
    from pipeline.exec.executor import TWO_IN_A_ROW
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2 and (x, y) not in ((4, 1), (4, 3))}
    world = make_world(cells=cells)
    world.map.objects = [trainer(4, 1), ObjectEvent(local_id=2, graphics_id=0, x=4, y=3, elevation=0, script=SCRIPT,
                                                    flag_id=0, movement_type=7, trainer_type=1, trainer_range=3)]
    sim = Sim(world, pos=(0, 2), party=(10, 10))
    sim.s.objects = [Obj(1, 4, 1, 0, 0, False), Obj(2, 4, 3, 0, 0, False)]
    r = make(sim).walk_to(7, 2)
    assert r["two_trainers"] is True and TWO_IN_A_ROW in r["hint"] and "(4, 1)" in r["hint"] and "(4, 3)" in r["hint"]
    # _two_on_fight_way: a single trainer's stop with a two-trainer tile further on
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2 and (x, y) not in ((2, 1), (5, 1), (5, 3))}
    world = make_world(cells=cells)
    world.map.objects = [trainer(2, 1, rng=1),
                         ObjectEvent(local_id=2, graphics_id=0, x=5, y=1, elevation=0, script=SCRIPT, flag_id=0,
                                     movement_type=FACE_DOWN, trainer_type=1, trainer_range=1),
                         ObjectEvent(local_id=3, graphics_id=0, x=5, y=3, elevation=0, script=SCRIPT, flag_id=0,
                                     movement_type=7, trainer_type=1, trainer_range=1)]
    sim = Sim(world, pos=(0, 2), party=(10, 10))
    sim.s.objects = [Obj(1, 2, 1, 0, 0, False), Obj(2, 5, 1, 0, 0, False), Obj(3, 5, 3, 0, 0, False)]
    r = make(sim).walk_to(7, 2)
    assert r["reason"] == "trainer_ahead" and TWO_IN_A_ROW in r["hint"]
    assert "(5, 1)" in r["hint"] and "(5, 3)" in r["hint"]
    # one trainer alone: no two-in-a-row text
    sim, ex = setup(corridor(), trainer(4, 1))
    r = ex.walk_to(7, 2)
    assert r["reason"] == "trainer_ahead" and "two_trainers" not in r
    assert TWO_IN_A_ROW not in r["hint"] and "party_order cannot run" not in r["hint"]


def test_help_topics_mention_two_battles_in_a_row():
    from pipeline import guide
    for topic in ("walking", "doubles"):
        t = str(guide.help_info(topic))
        assert "two battles in a row" in t and "no turn on the field between" in t, topic
