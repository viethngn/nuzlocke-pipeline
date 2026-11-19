"""walk_to and trainer sight lines (tides-03: a hurt party walked into two trainers on Route 102)."""
from pipeline.exec.navigator import TRAINER_FLAGS_START, sight_tiles
from pipeline.state.reader import Obj
from pipeline.world.mapdata import ObjectEvent
from pipeline.world.rom_image import RomImage
from tests.test_executor import H, W, Sim, make, make_world

SCRIPT = 0x08000000
ROM = RomImage.from_bytes(bytes([0x5C, 0x00, 0x3E, 0x01]) + bytes(60))     # trainerbattle 0, trainer 318
FACE_DOWN, LOOK_AROUND = 8, 1


def trainer(x, y, movement=FACE_DOWN, rng=3):
    return ObjectEvent(local_id=1, graphics_id=0, x=x, y=y, elevation=0, script=SCRIPT, flag_id=0,
                       movement_type=movement, trainer_type=1, trainer_range=rng)


def setup(world, t, pos=(0, 2), flags=b"", rom=None):
    world.map.objects = [t]
    sim = Sim(world, pos=pos)
    sim.s.objects = [Obj(1, t.x, t.y, 0, 0, False)]
    sim.s.flags = flags
    ex = make(sim)
    ex.rom = rom
    return sim, ex


def corridor():
    """Only row 2 is open, plus the trainer's own tile (4, 1) looking down onto it."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2 and (x, y) != (4, 1)}
    return make_world(cells=cells)


def test_goes_around_a_sight_line_when_it_can():
    sim, ex = setup(make_world(), trainer(4, 0))
    r = ex.walk_to(7, 2)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2)
    assert r["trainers"] == {"avoided": True, "on_path": []}


def test_stops_before_the_first_seen_tile_when_there_is_no_way_round():
    sim, ex = setup(corridor(), trainer(4, 1))
    r = ex.walk_to(7, 2)
    assert r["status"] == "interrupted" and r["reason"] == "trainer_ahead"
    assert (sim.s.x, sim.s.y) == (3, 2) and r["steps"] == 3
    assert "fight_trainers=True" in r["hint"] and "(4, 1)" in r["hint"] and "A 10/20" in r["hint"]
    assert r["trainers"]["avoided"] is False and r["trainers"]["on_path"][0]["at"] == [4, 1]


def test_fight_trainers_walks_on():
    sim, ex = setup(corridor(), trainer(4, 1))
    r = ex.walk_to(7, 2, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (7, 2)
    assert r["trainers"]["avoided"] is False


def test_beaten_trainer_is_ignored():
    flags = bytearray(400)
    n = TRAINER_FLAGS_START + 318
    flags[n // 8] |= 1 << (n % 8)
    sim, ex = setup(corridor(), trainer(4, 1), flags=bytes(flags), rom=ROM)
    r = ex.walk_to(7, 2)
    assert r["status"] == "done" and "trainers" not in r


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
