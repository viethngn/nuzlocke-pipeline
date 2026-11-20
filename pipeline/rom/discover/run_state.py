"""``run_state`` discovery (test runs only: `discover` checks `require_test_run`): the RAM byte an auto-run toggle
key flips, and the player avatar's tile-transition byte, which times a step (8 frames running, 16 walking).
Self-driving from the overworld on an open outdoor tile with no grass or trainer in reach.

Seaglass (measured live): R opens "Auto Run Enabled." / "Auto Run Disabled." (profile mechanics.run.messages) and
nothing moves until A closes it. So each tap is read (the message labels the sample on or off: no order is assumed),
closed with one A, and only then sampled; an open box flips window and script-lock bytes. TAPS (even) taps leave
auto-run as found; between taps the player steps one tile out and back, timed. The byte is the one steady inside every
sample, equal across samples of one label and different between the labels. Any other text stops the step with
nothing more pressed.
"""

from __future__ import annotations

from typing import Callable

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.exec.dialogue import close_message
from pipeline.rom.discover.core import IDLE_FRAMES, Found, Snapshot, snapshot
from pipeline.rom.discover.field_menus import _player_object

PRODUCES = ("symbol:autoRun", "layout:AutoRun", "layout:PlayerAvatar")
TRANSITION_OFF = 3      # tileTransitionState right after runningState (+2, discovered): the vanilla order, checked here
SAMPLE_FRAMES = 40
MIN_GAP = 4             # a run step (8 frames) and a walk step (16) differ by far more than polling noise
TAPS = 4                # even: auto-run ends as found
WAIT_FRAMES, CHUNK = 60, 10
DIRS = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}
OPPOSITE = {"Up": "Down", "Down": "Up", "Left": "Right", "Right": "Left"}

Screen = Callable[[EmuClient], tuple[str, str | None]]     # (mode, text on screen)


def labelled_bytes(samples: list[tuple[bool, list[Snapshot]]]) -> list[tuple[int, int, int]]:
    """(address, mask, on value) of bytes steady within every sample, one value per label, differing between them."""
    on = [snaps for lab, snaps in samples if lab]
    off = [snaps for lab, snaps in samples if not lab]
    if not on or not off:
        return []
    out = []
    for base, b0 in on[0][0].items():
        f0 = off[0][0][base]
        for i in range(len(b0)):
            v_on, v_off = b0[i], f0[i]
            if v_on == v_off:
                continue
            if all(s[base][i] == v_on for snaps in on for s in snaps) and \
                    all(s[base][i] == v_off for snaps in off for s in snaps):
                mask = v_on ^ v_off
                out.append((base + i, mask, v_on & mask))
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


def _wait(c: EmuClient, screen: Screen, done) -> tuple[str, str | None]:
    mode, text = screen(c)
    waited = 0
    while not done(mode, text) and waited < WAIT_FRAMES:
        c.advance(CHUNK)
        waited += CHUNK
        mode, text = screen(c)
    return mode, text


def step_run_state(c: EmuClient, out: Found, facts: dict, screen: Screen) -> bool:
    """`facts`: profile mechanics.run ({key, messages: {on, off}}); `screen`: reads (mode, text)."""
    def pending(why: str) -> bool:
        out.pending["autoRun"] = why
        return False

    key, msgs = facts.get("key") or "R", facts.get("messages") or {}
    if not (msgs.get("on") and msgs.get("off")):
        return pending("profile mechanics.run has no messages {on, off} (the toggle's texts); pressed nothing")
    if "gPlayerAvatar" not in out.symbols or "gObjectEvents" not in out.symbols:
        return pending("needs gPlayerAvatar and gObjectEvents (field_menus, objects); pressed nothing")
    avatar = out.symbols["gPlayerAvatar"].addr
    me = _player_object(c, out.symbols["gObjectEvents"].addr)
    if me is None or screen(c)[0] != "overworld":
        return pending("not standing free in the overworld; pressed nothing")
    obj = me[2]
    c.advance(IDLE_FRAMES)
    if c.read(avatar + TRANSITION_OFF, 1)[0]:
        return pending(f"avatar byte +{TRANSITION_OFF} is not 0 while idle: not the tile-transition state; pressed nothing")
    free = next((d for d in DIRS if time_step(c, avatar, obj, d)[0]), None)
    if free is None:
        return pending("no free tile next to the player (stand on an open outdoor tile); no step taken")
    time_step(c, avatar, obj, OPPOSITE[free])

    samples, times = [], {True: [], False: []}
    c.advance(IDLE_FRAMES)
    first = [snapshot(c)]
    c.advance(IDLE_FRAMES)
    first.append(snapshot(c))
    for n in range(1, TAPS + 1):
        c.press([KeyPress(keys=(key,), hold=2, release=8)])
        mode, text = _wait(c, screen, lambda m, t: m == "dialogue" and bool(t))
        flat = " ".join((text or "").split())
        label = True if msgs["on"] in flat else False if msgs["off"] in flat else None
        if label is None:
            return pending(f"tap {n} of {key} showed {text!r} (mode {mode}), not {msgs['on']!r} / {msgs['off']!r}; "
                           f"nothing more pressed: the game is left as it is (auto-run toggled {n}x)")
        closed, mode, text, _ = close_message(c, screen, lambda t: flat in " ".join(t.split()))
        if not closed:
            return pending(f"A did not close {flat!r} (mode {mode}, text {text!r}); left there (auto-run toggled {n}x)")
        if n == 1:
            samples.append((not label, first))  # before the first tap: the other state
        c.advance(IDLE_FRAMES)
        snaps = [snapshot(c)]
        c.advance(IDLE_FRAMES)
        snaps.append(snapshot(c))
        moved, d = time_step(c, avatar, obj, free)
        back, _ = time_step(c, avatar, obj, OPPOSITE[free])
        if moved:
            times[label].append(d)
        c.advance(IDLE_FRAMES)
        snaps.append(snapshot(c))
        samples.append((label, snaps))

    timing = ""
    if times[True] and times[False] and max(times[True]) + MIN_GAP <= min(times[False]):
        out.layouts.setdefault("PlayerAvatar", {})["tile_transition_off"] = TRANSITION_OFF
        out.layouts.setdefault("PlayerAvatar.evidence", {})["tile_transition_off"] = (
            f"0 while idle; busy {times[True]} frames per step with auto-run on, {times[False]} off")
    else:
        timing = f"; steps were not faster with auto-run on (on {times[True]}, off {times[False]}): no step timing written"
    cands = labelled_bytes(samples)
    if len(cands) != 1:
        return pending(f"{len(cands)} bytes follow the {key} messages over {len(samples)} samples: "
                       + ", ".join(f"0x{a:08X}&0x{m:02X}" for a, m, _ in cands[:10]) + timing)
    addr, mask, on = cands[0]
    out.pending.pop("autoRun", None)
    out.add("autoRun", addr, 1, f"bits 0x{mask:02X} read 0x{on:02X} in every sample after {msgs['on']!r} and the other "
                                f"value after {msgs['off']!r} ({len(samples)} samples, steady while idle and walking)"
                                + timing)
    out.layouts["AutoRun"] = {"mask": mask, "on": on}
    return True
