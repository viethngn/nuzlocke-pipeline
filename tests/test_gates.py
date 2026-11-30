"""Rotating gates judged as the engine judges a move (fix round 5, Task 17; survey Q2, the T17 override)."""
from pipeline.rom.extract.gates import ARM_LAYOUT, PUSH, PUSH_ORDER, SWEPT
from pipeline.world.gates import GateRoom

# the engine tables as rotating_gates.json writes them; the gates in these tests are made up
TABLES = {"push": [list(PUSH[d]) for d in PUSH_ORDER], "swept_cw": SWEPT["swept_cw"], "swept_acw": SWEPT["swept_acw"],
          "arm_layout": ARM_LAYOUT}
L1, T1 = 0, 4


def puzzle(*gates):
    return {"gates": [{"at": [x, y], "shape": s, "orientation": o} for x, y, s, o in gates],
            "orientation_vars": {"var": 0x4000}}


def room(*gates):
    return GateRoom(puzzle(*gates), TABLES)


def open_floor(walls=()):
    return lambda x, y: (x, y) in walls


def test_orientations_one_byte_per_gate_from_the_variables():
    """Task 2's bytes on entering Fortree Gym (01 02 01 01 00 00 00 02): gate k is byte k from variable 0x4000."""
    r = room(*[(k, 0, L1, 0) for k in range(8)])
    vals = {0x4000: 0x0201, 0x4001: 0x0101, 0x4002: 0x0000, 0x4003: 0x0200}
    assert r.orient_from_vars(vals.get) == (1, 2, 1, 1, 0, 0, 0, 2)
    assert r.orient_from_vars({**vals, 0x4003: None}.get) is None              # one unread variable: unread
    assert r.orient_from_vars({**vals, 0x4001: 0x0104}.get) is None            # gate 2 reads 4: out of range


def test_a_push_turns_the_gate_and_the_way_back_turns_it_back():
    """Task 2's live push: a T1 gate at orientation 0, the step west off its tile turns it clockwise (0 -> 1); the
    step east back onto it turns it anticlockwise (1 -> 0)."""
    r = room((3, 3, T1, 0))
    assert r.move_effect((2, 3), "left", (0,), open_floor()) == (0, (1,))
    assert r.move_effect((3, 3), "right", (1,), open_floor()) == (0, (0,))


def test_a_swept_tile_with_collision_blocks_and_a_move_away_from_the_arms_is_free():
    r = room((3, 3, T1, 0))
    assert r.move_effect((2, 3), "left", (0,), open_floor({(3, 2)})) == (0, None)    # (3, 2) is in the swing
    assert r.move_effect((3, 2), "up", (0,), open_floor()) == (0, (3,))              # across the E arm
    assert r.move_effect((2, 2), "up", (0,), open_floor()) is None                   # the W edge: T1 has no arm there
    assert r.move_effect((6, 6), "left", (0,), open_floor()) is None                 # outside the gate's box


def test_the_first_gate_with_an_arm_there_decides():
    """Two gates whose boxes share the destination: the first one in config order without that arm is skipped."""
    r = room((3, 3, L1, 2), (3, 3, T1, 0))          # L1 at 180 has S and W arms, not the N arm crossed here
    assert r.move_effect((3, 2), "right", (2, 0), open_floor()) == (1, (2, 1))


def test_arm_tiles_mark_the_edges_the_arms_lie_on():
    """L1 at orientation 0: arms N (the left edge of the tile above the pivot's tile) and E (that tile's top edge);
    T1 adds S (its left edge), so the pivot's tile carries both: `+`."""
    assert room((3, 3, L1, 0)).arm_tiles((0,)) == {(3, 2): "|", (3, 3): "="}
    assert room((3, 3, T1, 0)).arm_tiles((0,)) == {(3, 2): "|", (3, 3): "+"}
    assert room((3, 3, L1, 1)).arm_tiles((1,)) == {(3, 3): "+"}                  # E and S after a clockwise turn


def test_turns_name_each_gate_that_moved():
    r = room((3, 3, L1, 0), (5, 1, T1, 2))
    assert r.turns((0, 2), (1, 2)) == [{"gate": 0, "at": [3, 3], "from": 0, "to": 1}]
