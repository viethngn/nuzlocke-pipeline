"""``run_state`` discovery (test runs only: `discover` checks `require_test_run`): the player avatar's
tile-transition byte, which times a step (8 frames running, 16 walking), and the RAM byte an auto-run toggle key
(Seaglass: R, D-026) flips. Self-driving from the overworld on an open outdoor tile with no grass or trainer in reach:
one-tile steps out and back, the key tapped twice, so the player ends where he started with auto-run as found.

The auto-run byte is found by structure: steady while idle and across steps, changed by the first tap, back after the
second. Which value means on is the one under which the step went faster.
"""

from __future__ import annotations

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.discover.core import IDLE_FRAMES, Found, Snapshot, snapshot
from pipeline.rom.discover.field_menus import _player_object

PRODUCES = ("symbol:autoRun", "layout:AutoRun", "layout:PlayerAvatar")
TRANSITION_OFF = 3      # tileTransitionState right after runningState (+2, discovered): the vanilla order, checked here
SAMPLE_FRAMES = 40
MIN_GAP = 4             # a run step (8 frames) and a walk step (16) differ by far more than polling noise
DIRS = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}
OPPOSITE = {"Up": "Down", "Down": "Up", "Left": "Right", "Right": "Left"}


def toggle_bytes(idle: Snapshot, idle2: Snapshot, flipped: Snapshot, flipped2: Snapshot,
                 back: Snapshot) -> list[tuple[int, int]]:
    """(address, changed bits) of bytes steady while idle (idle == idle2) and across steps (flipped == flipped2),
    changed by the first tap (flipped != idle) and restored by the second (back == idle)."""
    out = []
    for base, a in idle.items():
        a2, f, f2, b = idle2[base], flipped[base], flipped2[base], back[base]
        for i, v in enumerate(a):
            if a2[i] == v and f[i] != v and f2[i] == f[i] and b[i] == v:
                out.append((base + i, v ^ f[i]))
    return out


def time_step(c: EmuClient, avatar: int, obj: int, key: str) -> tuple[bool, int]:
    """Tap `key` (a first tap may only turn the player): (moved one tile, frames the transition byte was busy)."""
    for _ in range(2):
        start = c.read(obj + 0x10, 4)
        c.press([KeyPress(keys=(key,), hold=2, release=0)])
        busy = 0
        for _ in range(SAMPLE_FRAMES):
            busy += c.read(avatar + TRANSITION_OFF, 1)[0] != 0
            c.advance(1)
        if c.read(obj + 0x10, 4) != start:
            return True, busy + 2              # the press's own frames
        c.advance(IDLE_FRAMES)
    return False, 0


def step_run_state(c: EmuClient, out: Found, key: str = "R") -> bool:
    # shortcut: the toggle key is R (Seaglass, D-026); pass the profile's mechanics.run.key when another ROM needs it
    if "gPlayerAvatar" not in out.symbols or "gObjectEvents" not in out.symbols:
        out.pending["autoRun"] = "needs gPlayerAvatar and gObjectEvents (field_menus, objects); pressed nothing"
        return False
    avatar = out.symbols["gPlayerAvatar"].addr
    me = _player_object(c, out.symbols["gObjectEvents"].addr)
    if me is None:
        out.pending["autoRun"] = "no active player object; pressed nothing"
        return False
    obj = me[2]
    c.advance(IDLE_FRAMES)
    if c.read(avatar + TRANSITION_OFF, 1)[0]:
        out.pending["autoRun"] = f"avatar byte +{TRANSITION_OFF} is not 0 while idle: not the tile-transition state"
        return False
    free = None
    for d in DIRS:                              # a direction with a free tile: one step out, one back
        moved, d0 = time_step(c, avatar, obj, d)
        if moved:
            time_step(c, avatar, obj, OPPOSITE[d])
            free = d
            break
    if free is None:
        out.pending["autoRun"] = "no free tile next to the player (stand on an open outdoor tile); no step taken"
        return False

    def cycle() -> int:
        time_step(c, avatar, obj, free)
        return time_step(c, avatar, obj, OPPOSITE[free])[1]

    def tap() -> None:
        c.press([KeyPress(keys=(key,), hold=2, release=8)])
        c.advance(IDLE_FRAMES)

    c.advance(IDLE_FRAMES)
    s0 = snapshot(c)
    c.advance(IDLE_FRAMES)
    s0b = snapshot(c)
    tap()
    s1 = snapshot(c)
    d1 = cycle()
    c.advance(IDLE_FRAMES)
    s1b = snapshot(c)
    tap()
    s2 = snapshot(c)
    if d0 >= 6 and d1 >= 6:
        pa = out.layouts.setdefault("PlayerAvatar", {})
        pa["tile_transition_off"] = TRANSITION_OFF
        out.layouts.setdefault("PlayerAvatar.evidence", {})["tile_transition_off"] = (
            f"0 while idle, busy {d0} frames over a step before {key} and {d1} after it")
    if abs(d0 - d1) < MIN_GAP:
        out.pending["autoRun"] = (f"{key} did not change the step's speed ({d0} vs {d1} frames): running is not allowed "
                                  f"here (indoors?) or {key} is not the toggle")
        return False
    cands = toggle_bytes(s0, s0b, s1, s1b, s2)
    if len(cands) != 1:
        out.pending["autoRun"] = (f"{len(cands)} bytes flip with {key} and back: "
                                  + ", ".join(f"0x{a:08X}&0x{m:02X}" for a, m in cands[:8]))
        return False
    addr, mask = cands[0]
    on_snap = s1 if d1 < d0 else s0                           # the faster steps ran
    on = c_byte(on_snap, addr) & mask
    out.pending.pop("autoRun", None)
    out.add("autoRun", addr, 1, f"bits 0x{mask:02X} flip with each {key} tap and stay put while idle and walking; "
                                f"steps took {d0} frames before the first tap, {d1} after: on reads 0x{on:02X}")
    out.layouts["AutoRun"] = {"mask": mask, "on": on}
    return True


def c_byte(snap: Snapshot, addr: int) -> int:
    base = max(b for b in snap if b <= addr)
    return snap[base][addr - base]
