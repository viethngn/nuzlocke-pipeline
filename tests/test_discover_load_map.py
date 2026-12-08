"""`load_map` discovery: CB2_LoadMap from callback2 read per frame across a warp, backed by its ROM literal pool."""
import struct

from pipeline.rom.discover.core import Found
from pipeline.rom.discover.load_map import step_load_map
from pipeline.rom.profile import Symbol

GMAIN, OW, LOAD, CHANGE, LOAD2 = 0x030022C0, 0x08085A91, 0x08086001, 0x08086101, 0x08086201


class Client:
    """callback2 reads overworld until the walk key is pressed; then the warp trail ``values`` plays."""
    def __init__(self, values):
        self.values, self.i, self.pressed = values, 0, []

    def press(self, seq):
        self.pressed += [s.keys for s in seq]
        return 0

    def batch(self, cmds):
        if not self.pressed:
            return [[struct.pack("<I", OW).hex()] if n == "read_ranges" else {"frame": 0} for n, _ in cmds]
        out = []
        for name, _ in cmds:
            if name == "read_ranges":
                v = self.values[min(self.i, len(self.values) - 1)]
                out.append([struct.pack("<I", v).hex()])
            else:
                self.i += 1
                out.append({"frame": self.i})
        return out


class Rom:
    def __init__(self, pool):
        self.pool = pool

    def bytes_at(self, addr, n):
        words = [0x46C0B500] * (n // 4)
        if addr == LOAD & ~1:
            words[-len(self.pool):] = self.pool
        return struct.pack(f"<{n // 4}I", *words)


def found():
    f = Found()
    f.symbols["gMain"] = Symbol(GMAIN, 8, ["t"])
    f.mode_signatures["overworld"] = OW
    return f


WARP = [OW] * 50 + [LOAD, CHANGE, LOAD2, LOAD2] + [OW] * 10


def test_records_cb2_loadmap_when_its_pool_loads_the_next_two_and_gmain():
    f, c, asked = found(), Client(WARP), []
    assert step_load_map(c, lambda q: asked.append(q) or " Up ", f, Rom([CHANGE, GMAIN, LOAD2]))
    assert f.mode_signatures["load_map"] == LOAD and "load_map" not in f.pending
    assert c.pressed == [("Up",)] and "up, down, left or right" in asked[0]     # the step walks, the answer's way


def test_a_bad_direction_presses_nothing():
    f, c = found(), Client(WARP)
    assert not step_load_map(c, lambda q: "the door", f, Rom([CHANGE, GMAIN, LOAD2]))
    assert c.pressed == [] and f.pending["load_map"] == "answer 'the door' is not up/down/left/right; pressed nothing"
    assert "load_map" not in f.mode_signatures


def test_writes_nothing_without_rom_backing_or_without_a_warp():
    f = found()
    assert not step_load_map(Client(WARP), lambda q: "left", f, Rom([CHANGE, LOAD2]))      # no gMain in the pool
    assert "load_map" not in f.mode_signatures and "does not load" in f.pending["load_map"]
    f = found()
    assert not step_load_map(Client([OW] * 5), lambda q: "down", f, Rom([CHANGE, GMAIN, LOAD2]))
    assert "no warp seen" in f.pending["load_map"] and "load_map" not in f.mode_signatures
