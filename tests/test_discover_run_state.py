"""run_state discovery against a fake game: steps out and back, R tapped twice, never run live here."""
import struct

import pytest

from pipeline import dev
from pipeline.rom.discover.core import EWRAM, IWRAM, Found
from pipeline.rom.discover.run_state import step_run_state, toggle_bytes
from pipeline.rom.profile import Symbol

OBJS, AVATAR, AUTORUN, CLOCK, STEPS = 0x02005000, 0x0200588C, 0x02001234, 0x03000100, 0x02002000
DELTA = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}
FACE = {"Down": 1, "Up": 2, "Left": 3, "Right": 4}


class Game:
    """Tap facing another way: turn. Facing: one step, 8 frames with auto-run on, 16 off (or no change if `no_run`)."""

    def __init__(self, auto=False, r_toggles=True, no_run=False, walls=()):
        self.mem = {EWRAM[0]: bytearray(EWRAM[1]), IWRAM[0]: bytearray(IWRAM[1])}
        self.auto, self.r_toggles, self.no_run, self.walls = auto, r_toggles, no_run, set(walls)
        self.x, self.y, self.facing, self.busy = 5, 5, "Down", 0
        self.r_taps = 0
        self.sync()

    def _buf(self, addr):
        base = EWRAM[0] if addr < IWRAM[0] else IWRAM[0]
        return self.mem[base], addr - base

    def poke(self, addr, v):
        b, i = self._buf(addr)
        b[i] = v & 0xFF

    def sync(self):
        b, i = self._buf(OBJS)
        struct.pack_into("<I", b, i, 1 | (1 << 16))
        struct.pack_into("<HH", b, i + 0x10, self.x, self.y)
        struct.pack_into("<H", b, i + 0x18, FACE[self.facing])
        self.poke(AVATAR, 0x21)
        self.poke(AVATAR + 3, 1 if self.busy else 0)
        self.poke(AUTORUN, 0x40 | (0x01 if self.auto else 0))

    def read(self, addr, n):
        b, i = self._buf(addr)
        return bytes(b[i:i + n])

    def read_many(self, ranges):
        return [self.read(a, n) for a, n in ranges]

    def press(self, seq):
        k = seq[0]
        key = k.keys[0]
        if key == "R":
            self.r_taps += 1
            self.auto = self.auto != self.r_toggles
        elif key != self.facing:
            self.facing = key
        else:
            dx, dy = DELTA[key]
            if (self.x + dx, self.y + dy) not in self.walls:
                self.x, self.y = self.x + dx, self.y + dy
                self.busy = 8 if (self.auto and not self.no_run) else 16
                b, i = self._buf(STEPS)
                b[i] = (b[i] + 1) & 0xFF                    # a step counter: noise across steps
        self.advance(k.hold + k.release)

    def advance(self, n):
        for _ in range(n):
            self.busy = max(0, self.busy - 1)
            b, i = self._buf(CLOCK)
            b[i] = (b[i] + 1) & 0xFF                        # a frame counter: noise while idle
        self.sync()


def found():
    out = Found()
    out.symbols = {"gPlayerAvatar": Symbol(AVATAR, 8), "gObjectEvents": Symbol(OBJS, 0x240)}
    out.layouts = {"PlayerAvatar": {"flags_off": 0, "running_state_off": 2}}
    return out


@pytest.mark.parametrize("auto", [False, True])
def test_finds_the_auto_run_byte_and_which_value_is_on(auto):
    g, out = Game(auto=auto), found()
    assert step_run_state(g, out) is True
    assert out.symbols["autoRun"].addr == AUTORUN and out.layouts["AutoRun"] == {"mask": 0x01, "on": 0x01}
    assert out.layouts["PlayerAvatar"]["tile_transition_off"] == 3
    assert (g.x, g.y, g.auto, g.r_taps) == (5, 5, auto, 2)      # left where and as found


def test_a_key_that_does_not_change_the_speed_is_pending():
    g, out = Game(no_run=True), found()
    assert step_run_state(g, out) is False
    assert "did not change the step's speed" in out.pending["autoRun"] and "autoRun" not in out.symbols


def test_boxed_in_takes_no_step():
    g = Game(walls={(5, 4), (5, 6), (4, 5), (6, 5)})
    out = found()
    assert step_run_state(g, out) is False and "no free tile" in out.pending["autoRun"] and g.r_taps == 0


def test_toggle_bytes_needs_steady_flip_and_back():
    base = EWRAM[0]
    s = lambda *v: {base: bytes(v)}                                        # noqa: E731
    #            steady-flip  noisy   flips-but-stays   steps-change
    assert toggle_bytes(s(0, 1, 0, 3), s(0, 2, 0, 3), s(1, 3, 1, 3), s(1, 4, 1, 4), s(0, 5, 1, 4)) == [(base, 1)]


def test_discover_refuses_run_state_outside_a_test_run(monkeypatch):
    from pipeline.rom.discover import runner

    def no(_rom):
        raise dev.DevError("real runs never")
    monkeypatch.setattr(dev, "require_test_run", no)
    with pytest.raises(dev.DevError):
        runner.discover("seaglass-3.0-b9f4d332", only={"run_state"})
