"""run_state discovery against a fake Seaglass: R opens "Auto Run Enabled." / "Auto Run Disabled.", nothing moves
until A closes it, and the open box flips its own bytes (window, script lock). Never run live here."""
import struct

import pytest

from pipeline import dev
from pipeline.rom.charmap import encode_text
from pipeline.rom.discover.core import EWRAM, IWRAM, Found
from pipeline.rom.discover.progress import Progress
from pipeline.rom.discover.run_state import labelled_bytes, step_run_state
from pipeline.rom.profile import Symbol

OBJS, AVATAR, CLOCK, STEPS, WINDOW, LOCK = 0x02005000, 0x0200588C, 0x03000100, 0x02002000, 0x030068B0, 0x0201D350
SB2_PTR, SB2 = 0x030051BC, 0x0200B9AC          # measured on Seaglass: the flag is SaveBlock2 + 0xF2C, bit 0
AUTORUN = SB2 + 0xF2C
STRBUF = 0x0203B12F                            # the message's own string buffer: it keeps the last text
DELTA = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}
FACE = {"Down": 1, "Up": 2, "Left": 3, "Right": 4}
FACTS = {"kind": "auto_run_toggle", "key": "R", "messages": {"on": "Auto Run Enabled.", "off": "Auto Run Disabled."}}


class Game:
    """Tap facing another way: turn. Facing: one step, 8 frames with auto-run on, 16 off (or 16 always: `no_run`).
    R toggles auto-run and opens its message; while it is open only A (closes it) does anything."""

    def __init__(self, auto=False, no_run=False, walls=(), text=None):
        self.mem = {EWRAM[0]: bytearray(EWRAM[1]), IWRAM[0]: bytearray(IWRAM[1])}
        self.auto, self.no_run, self.walls, self.other_text = auto, no_run, set(walls), text
        self.x, self.y, self.facing, self.busy = 5, 5, "Down", 0
        self.r_taps, self.box, self.windows, self.printing, self.a_presses = 0, None, 0, 0, 0
        self.last_msg = None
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
        b, i = self._buf(SB2_PTR)
        struct.pack_into("<I", b, i, SB2)
        if self.last_msg:                                    # 0x06 then the word, as seen live
            word = encode_text(self.last_msg.split()[-1].strip("."))
            b, i = self._buf(STRBUF)
            b[i:i + 12] = (bytes([0x06]) + word + bytes(12))[:12]
        self.poke(LOCK, 0x80 if self.box else 0)            # the open box's own bytes
        self.poke(WINDOW, self.windows)                      # a window id that changes each time a box opens

    def screen(self, _c):
        return ("dialogue", self.box) if self.box else ("overworld", None)

    def read(self, addr, n):
        b, i = self._buf(addr)
        return bytes(b[i:i + n])

    def read_many(self, ranges):
        return [self.read(a, n) for a, n in ranges]

    def press(self, seq):
        k = seq[0]
        key = k.keys[0]
        if self.box:
            if key == "A":
                self.a_presses += 1
                if self.printing:              # an A while the text prints only finishes it
                    self.printing = 0
                else:
                    self.box = None
        elif key == "R":
            self.r_taps += 1
            self.auto = not self.auto
            self.windows += 1
            self.printing = 40
            self.box = self.other_text or FACTS["messages"]["on" if self.auto else "off"]
            self.last_msg = self.box
        elif key in DELTA and key != self.facing:
            self.facing = key
        elif key in DELTA:
            dx, dy = DELTA[key]
            if (self.x + dx, self.y + dy) not in self.walls:
                self.x, self.y = self.x + dx, self.y + dy
                self.busy = 5 if (self.auto and not self.no_run) else 8     # busy frames read live
                b, i = self._buf(STEPS)
                b[i] = (b[i] + 1) & 0xFF                    # a step counter: noise across steps
        self.advance(k.hold + k.release)

    def advance(self, n):
        for _ in range(n):
            self.busy = max(0, self.busy - 1)
            self.printing = max(0, self.printing - 1)
            b, i = self._buf(CLOCK)
            b[i] = (b[i] + 1) & 0xFF                        # a frame counter: noise while idle
        self.sync()


def found():
    out = Found()
    out.symbols = {"gPlayerAvatar": Symbol(AVATAR, 8), "gObjectEvents": Symbol(OBJS, 0x240),
                   "gSaveBlock2Ptr": Symbol(SB2_PTR, 4)}
    out.layouts = {"PlayerAvatar": {"flags_off": 0, "running_state_off": 2}}
    return out


@pytest.mark.parametrize("auto", [False, True])
def test_finds_the_flag_as_a_save_block_offset_and_drops_the_message_buffer(auto):
    """Live 7e0e6ce: 16 candidates, the flag (SaveBlock2+0xF2C) and the message's own string buffer."""
    g, out = Game(auto=auto), found()
    assert step_run_state(g, out, FACTS, g.screen) is True, out.pending
    assert "autoRun" not in out.symbols and out.symbols["sb2.autoRun"].addr == 0xF2C
    assert out.layouts["AutoRun"] == {"mask": 0x01, "on": 0x01}
    assert "gSaveBlock2Ptr" in out.symbols["sb2.autoRun"].evidence[0]
    assert out.layouts["PlayerAvatar"]["tile_transition_off"] == 3
    assert "[5, 5" in out.layouts["PlayerAvatar.evidence"]["tile_transition_off"]
    assert (g.x, g.y, g.auto, g.r_taps, g.box) == (5, 5, auto, 4, None)    # in the overworld, as found
    assert g.a_presses == 8                       # each box: one A finishes the printing text, one closes it


def test_no_speed_difference_still_finds_the_byte_but_writes_no_timing():
    g, out = Game(no_run=True), found()
    assert step_run_state(g, out, FACTS, g.screen) is True
    assert "tile_transition_off" not in out.layouts["PlayerAvatar"]
    assert "do not separate" in out.symbols["sb2.autoRun"].evidence[0]
    assert g.box is None and g.auto is False


def test_a_flag_outside_the_save_blocks_is_a_fixed_address():
    g, out = Game(), found()
    del out.symbols["gSaveBlock2Ptr"]
    assert step_run_state(g, out, FACTS, g.screen) is True
    assert out.symbols["autoRun"].addr == AUTORUN


def test_separates_uses_the_measured_ratio():
    from pipeline.rom.discover.run_state import separates
    assert separates([5, 5], [8, 8]) and separates([7, 8], [15, 16])
    assert not separates([5, 8], [8, 9]) and not separates([5, 7], [8, 8]) and not separates([], [8])


def test_another_text_stops_with_nothing_more_pressed():
    g, out = Game(text="Something else."), found()
    assert step_run_state(g, out, FACTS, g.screen) is False
    assert "Something else." in out.pending["autoRun"] and g.r_taps == 1 and g.box == "Something else."


def test_boxed_in_takes_no_step_and_no_tap():
    g = Game(walls={(5, 4), (5, 6), (4, 5), (6, 5)})
    out = found()
    assert step_run_state(g, out, FACTS, g.screen) is False and "no free tile" in out.pending["autoRun"]
    assert g.r_taps == 0


def test_without_the_messages_in_the_profile_nothing_is_pressed():
    g, out = Game(), found()
    assert step_run_state(g, out, {"kind": "auto_run_toggle", "key": "R"}, g.screen) is False
    assert "messages" in out.pending["autoRun"] and g.r_taps == 0 and (g.x, g.y) == (5, 5)


def test_labelled_bytes_needs_one_value_per_label():
    base = EWRAM[0]
    s = lambda *v: {base: bytes(v)}                                        # noqa: E731
    samples = [(False, [s(0, 5, 0), s(0, 5, 0)]), (True, [s(1, 6, 1), s(1, 6, 1)]),
               (False, [s(0, 7, 0), s(0, 7, 0)]), (True, [s(1, 8, 0), s(1, 8, 0)])]
    assert labelled_bytes(samples) == [(base, 1, 1)]          # byte 1 drifts, byte 2 does not follow the label


def test_a_step_that_found_nothing_is_pending_with_its_reason(tmp_path):
    p = Progress(tmp_path / "d.json", "x")
    p.pending("run_state", "10 bytes follow")
    e = p.steps[0]
    assert e["status"] == "pending" and e["reason"] == "10 bytes follow"


def test_discover_refuses_run_state_outside_a_test_run(monkeypatch):
    from pipeline.rom.discover import runner

    def no(_rom, **_):
        raise dev.DevError("real runs never")
    monkeypatch.setattr(dev, "require_test_run", no)
    with pytest.raises(dev.DevError):
        runner.discover("seaglass-3.0-b9f4d332", only={"run_state"})
