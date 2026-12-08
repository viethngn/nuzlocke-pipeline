"""Dialogue discovery step (sLockFieldControls, gStringVar4, sMenu, gWindows)."""

from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.charmap import decode_text, encode_text
from pipeline.rom.discover.core import (
    EWRAM, IDLE_FRAMES, Ask, Found, Snapshot, _read, _vanilla, snapshot,
)
from pipeline.rom.symbols import pret_tiebreak

DIALOGUE_SYMBOLS = ("sLockFieldControls", "gStringVar4", "sMenu", "gWindows")
DIALOGUE_PRIORS = {"sLockFieldControls": 0x03000F2C, "gStringVar4": 0x02021FC4,
                   "sMenu": 0x0203CD90, "gWindows": 0x02020004}
PC_PHRASE = "booted up the PC"
TEXT_GAP = 40
WINDOW_BYTES = 12
WINDOW_COUNT = 32
GOOD_BG = {0, 1, 2, 3, 0xFF}
PICK_NEAR = 0x400
PRINT_POLL = 10         # frames between checks that the message has finished printing
PRINT_POLLS = 30        # timeout: 300 frames, the wait that worked live on vanilla Emerald
B_PRESSES = 8


def _prior(name: str) -> int:
    return _vanilla(name) or DIALOGUE_PRIORS[name]


def find_lock_byte(snaps: list[Snapshot]) -> list[int]:
    """Bytes that are 0 in the first and last snapshots and 1 in all the middle ones."""
    first, last, mid = snaps[0], snaps[-1], snaps[1:-1]
    out: list[int] = []
    for base, d0 in first.items():
        d5 = last[base]
        mids = [m[base] for m in mid]
        for i, (a, b) in enumerate(zip(d0, d5)):
            if a == 0 and b == 0 and all(m[i] == 1 for m in mids):
                out.append(base + i)
    return out


def find_text_buffer(ewram: bytes, name: str, phrase: str = PC_PHRASE) -> list[int]:
    """Addresses where the encoded ``name`` is followed within 40 bytes by the encoded phrase."""
    nb, pb = encode_text(name)[:-1], encode_text(phrase)[:-1]
    out: list[int] = []
    i = ewram.find(nb)
    while i != -1:
        tail = ewram[i + len(nb): i + len(nb) + TEXT_GAP + len(pb)]
        if pb in tail:
            out.append(EWRAM[0] + i)
        i = ewram.find(nb, i + 1)
    return out


def find_menu_cursor(s2: Snapshot, s3: Snapshot, s4: Snapshot) -> list[int]:
    """Bytes that are x, x+1, x across Down then Up while a menu is open (raw candidates)."""
    out: list[int] = []
    for base, d2 in s2.items():
        d3, d4 = s3[base], s4[base]
        for i, (a, b, c) in enumerate(zip(d2, d3, d4)):
            if b == a + 1 and c == a and b < 0x80:
                out.append(base + i)
    return out


def menu_struct_ok(snap: Snapshot, cursor_addr: int) -> bool:
    """sMenu = cursor - 2: cursor+1 within [minCursorPos, maxCursorPos], windowId < 32."""
    raw = _read(snap, cursor_addr - 2, 12)
    if raw is None:
        return False
    cur, mn, mx, wid = raw[2], raw[3], raw[4], raw[5]
    return mn <= cur + 1 <= mx and wid < WINDOW_COUNT


def find_windows(s_open: Snapshot, s_closed: Snapshot, wid: int) -> list[int]:
    """EWRAM addresses G of a 32 x 12-byte window array where entry ``wid`` has bg != 0xFF
    while the menu is open and 0xFF once closed, and every entry has a plausible bg."""
    base = EWRAM[0]
    o, cl = s_open[base], s_closed[base]
    size = WINDOW_COUNT * WINDOW_BYTES
    out: list[int] = []
    for g in range(0, len(o) - size + 1, 4):
        e = g + wid * WINDOW_BYTES
        if o[e] == 0xFF or cl[e] != 0xFF:
            continue
        if all(o[g + k * WINDOW_BYTES] in GOOD_BG and cl[g + k * WINDOW_BYTES] in GOOD_BG
               for k in range(WINDOW_COUNT)):
            out.append(base + g)
    return out


def _pick(cands: list[int], prior: int) -> int | None:
    """The only candidate, or the nearest to ``prior`` if within PICK_NEAR of it and clearly
    separated from the runner-up; otherwise None (ambiguous). A lone candidate must lie in the prior's memory region
    (EWRAM 0x02..., IWRAM 0x03...): hacks move a symbol within its region (Seaglass sMenu), never across it."""
    if len(cands) == 1:
        return cands[0] if cands[0] >> 24 == prior >> 24 else None
    ranked = sorted(cands, key=lambda a: abs(a - prior))
    if (len(ranked) > 1 and abs(ranked[0] - prior) <= PICK_NEAR
            and abs(ranked[1] - prior) > abs(ranked[0] - prior) + PICK_NEAR):
        return ranked[0]
    return None


def _fmt_cands(cands: list[int]) -> str:
    shown = ", ".join(f"0x{a:08X}" for a in cands[:12])
    return f"{len(cands)} candidate(s): {shown}{' ...' if len(cands) > 12 else ''}"


def _record(out: Found, name: str, cands: list[int], size: int, why: str,
            addr_of=lambda a: a) -> int | None:
    prior = _prior(name)
    pick = _pick(cands, prior)
    pret = None if pick is not None else pret_tiebreak(out.sha1, name, [addr_of(a) for a in cands])
    if pret is not None:
        pick = next(a for a in cands if addr_of(a) == pret[0])
        out.pending.pop(name, None)
        out.add(name, pret[0], size, why, _fmt_cands(cands), pret[1])
        return pick
    if pick is None:
        out.pending[name] = (f"{why}; " + (_fmt_cands(cands) if cands else "no candidates")
                             + f"; not unique/near vanilla 0x{prior:08X}")
        return None
    out.pending.pop(name, None)
    out.add(name, addr_of(pick), size, why, _fmt_cands(cands), f"vanilla prior 0x{prior:08X}")
    return pick


def _wait_printed(c: EmuClient) -> None:
    """Advance until the message has finished printing: a poll writes no EWRAM byte that earlier polls
    did not (printing writes new glyph pixels each poll; idle only repeats counters and the arrow blink)."""
    prev, seen = snapshot(c, (EWRAM,))[EWRAM[0]], set()
    for i in range(PRINT_POLLS):
        c.advance(PRINT_POLL)
        cur = snapshot(c, (EWRAM,))[EWRAM[0]]
        changed = {k for k in range(len(cur)) if cur[k] != prev[k]} if cur != prev else set()
        if i >= 2 and changed <= seen:
            return
        seen |= changed
        prev = cur


def _player_name(c: EmuClient, ask: Ask, out: Found) -> str:
    sb2, nm = out.symbols.get("gSaveBlock2Ptr"), out.symbols.get("sb2.playerName")
    if sb2 and nm:
        ptr = struct.unpack("<I", c.read(sb2.addr, 4))[0]
        if EWRAM[0] <= ptr < EWRAM[0] + EWRAM[1]:
            got = decode_text(c.read(ptr + nm.addr, 8))
            if got:
                return got
    return ask("What is your character's name?").strip()


def step_dialogue(c: EmuClient, ask: Ask, out: Found) -> bool:
    """Find sLockFieldControls, gStringVar4, sMenu, gWindows at the bedroom PC.

    Never presses A while the PC menu is open (it would open ITEM STORAGE).
    """
    name = _player_name(c, ask, out)
    ask("Stand facing the PC in your bedroom, then press Enter")
    c.advance(IDLE_FRAMES)
    s0 = snapshot(c)

    def tap(key: str, wait: int = 30) -> None:
        c.press([KeyPress(keys=(key,), hold=4, release=20)])
        c.advance(wait)

    tap("A", 60)
    s1 = snapshot(c)
    for _ in range(2):          # wait for the message, pressing nothing
        if find_text_buffer(s1[EWRAM[0]], name):
            break
        c.advance(60)
        s1 = snapshot(c)
    texts = find_text_buffer(s1[EWRAM[0]], name)
    if not texts:               # no proof of the PC message: whatever opened may be a menu, so B only
        for _ in range(3):
            tap("B", 30)
        out.pending["dialogue"] = (f"A at the PC did not show {name!r} + {PC_PHRASE!r} in EWRAM (another "
                                   "PC line or player name?); B pressed to back out, nothing selected")
        return False
    out.pending.pop("dialogue", None)
    _wait_printed(c)            # an A while it still prints only speeds it up and the menu never opens
    s1 = snapshot(c)
    # The message is up (proof above); this one A closes it and opens the menu. No other A.
    tap("A", 30)
    _wait_printed(c)            # vanilla prints "What would you like to do?" first; the menu opens after it (D-554)
    s2 = snapshot(c)
    tap("Down", 10)
    s3 = snapshot(c)
    tap("Up", 10)
    s4 = snapshot(c)
    cursors = [a for a in find_menu_cursor(s2, s3, s4) if menu_struct_ok(s2, a)]
    s5, locks, prev = s4, [], None
    for _ in range(B_PRESSES):  # B only: cancels the menu, never selects
        tap("B", 30)
        s5 = snapshot(c)
        locks = find_lock_byte([s0, s1, s2, s3, s4, s5])
        if locks and locks == prev:     # same set after two presses: a one-off script byte does not end it
            break
        prev = locks

    lock = _record(out, "sLockFieldControls", locks, 1,
                   "u8 0 before/after, 1 while the PC message and menu show")
    ok_lock = lock is not None
    for _ in range(B_PRESSES):  # leave the overworld unlocked: B until the lock (or every candidate) reads 0
        if not any(c.read(a, 1)[0] for a in ([lock] if ok_lock else locks or [_prior("sLockFieldControls")])):
            break
        tap("B", 30)
    ok_text = _record(out, "gStringVar4", texts, 0x3E8,
                      f"EWRAM buffer holds the encoded name then {PC_PHRASE!r} within "
                      f"{TEXT_GAP} bytes") is not None
    menu = _record(out, "sMenu", cursors, 12, "byte x/x+1/x on Down/Up with menu struct shape",
                   addr_of=lambda a: a - 2)
    ok_win = False
    if menu is None:
        out.pending["gWindows"] = "needs sMenu.windowId; sMenu not found"
    else:
        wid = s2[EWRAM[0]][menu - 2 + 5 - EWRAM[0]]
        wins = find_windows(s2, s5, wid)
        ok_win = _record(out, "gWindows", wins, WINDOW_COUNT * WINDOW_BYTES,
                         f"entry {wid} (sMenu.windowId) bg != 0xFF with menu open, 0xFF after "
                         "close; all 32 bg values plausible") is not None
    return ok_lock and ok_text and menu is not None and ok_win
