"""Map grid, map header and object-event discovery steps."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import (
    EWRAM, IWRAM, ROM_RANGE, SETTLE_FRAMES, Ask, Found, _vanilla, snapshot,
)
from pipeline.world.mapdata import MAP_HEADER_SIZE
from pipeline.world.rom_image import RomError, RomImage

MAP_OFFSET = 7
OBJ_SLOTS = 16
OBJ_SIZE = 0x24
GAMEPLAY_OBJ_FLAGS_ACTIVE = 1 << 0
GAMEPLAY_OBJ_FLAGS_PLAYER = 1 << 16
FOLLOWER_LOCAL_ID = 0xFE
MAP_SYMBOLS = ("gBackupMapLayout", "gMapHeader")
OBJECT_SYMBOLS = ("gObjectEvents",)


def find_backup_layout(iwram: bytes, ewram_range: tuple[int, int] = EWRAM) -> list[int]:
    """Aligned IWRAM ``struct BackupMapLayout {s32 width; s32 height; u16 *map;}`` candidates."""
    lo, hi = ewram_range[0], ewram_range[0] + ewram_range[1]
    base = IWRAM[0]
    out: list[int] = []
    for off in range(0, len(iwram) - 12 + 1, 4):
        w, h, ptr = struct.unpack_from("<iiI", iwram, off)
        if 16 <= w <= 300 and 15 <= h <= 300 and lo <= ptr < hi:
            out.append(base + off)
    return out


def find_map_header(ewram: bytes, rom: RomImage, w: int, h: int) -> list[int]:
    """Aligned EWRAM addresses holding a MapHeader whose layout is (w - 15) x (h - 14)."""
    base = EWRAM[0]
    out: list[int] = []
    for off in range(0, len(ewram) - MAP_HEADER_SIZE + 1, 4):
        layout_ptr, events_ptr = struct.unpack_from("<II", ewram, off)
        if not (ROM_RANGE[0] <= layout_ptr < ROM_RANGE[1] and ROM_RANGE[0] <= events_ptr < ROM_RANGE[1]):
            continue
        try:
            if rom.s32(layout_ptr) == w - 15 and rom.s32(layout_ptr + 4) == h - 14:
                out.append(base + off)
        except RomError:
            continue
    return out


def find_player_object(ewram: bytes, px: int, py: int) -> list[int]:
    """Addresses of an active, isPlayer ObjectEvent whose currentCoords == (px+7, py+7)."""
    base = EWRAM[0]
    want = (px + MAP_OFFSET, py + MAP_OFFSET)
    need = GAMEPLAY_OBJ_FLAGS_ACTIVE | GAMEPLAY_OBJ_FLAGS_PLAYER
    out: list[int] = []
    for off in range(0, len(ewram) - OBJ_SIZE + 1, 4):
        flags = struct.unpack_from("<I", ewram, off)[0]
        if flags & need != need:
            continue
        if struct.unpack_from("<hh", ewram, off + 0x10) == want:
            out.append(base + off)
    return out


def _slot_ok(ewram: bytes, off: int) -> str | None:
    """'active' / 'cleared' / 'removed' if the 0x24-byte slot at ``off`` is well-formed, else None."""
    flags = struct.unpack_from("<I", ewram, off)[0]
    if flags & 1:   # active bit; flags is a little-endian u32 (live player bytes c1 80 01 00)
        x, y = struct.unpack_from("<hh", ewram, off + 0x10)
        return "active" if 0 <= x < 0x200 and 0 <= y < 0x200 else None
    if flags == 0 and ewram[off + 8: off + 11] == b"\xff\xff\xff":
        return "cleared"   # ClearObjectEvent: localId 0xFF, mapNum/mapGroup MAP_UNDEFINED
    if struct.unpack_from("<H", ewram, off + 4)[0] == 0 and ewram[off + 8]:     # 1.15.2 RemoveObjectEvent: the active bit
        x, y = struct.unpack_from("<hh", ewram, off + 0x10)     # and graphicsId cleared, localId and coords left behind
        return "removed" if 0 <= x < 0x200 and 0 <= y < 0x200 and (x or y) else None
    return None


def find_object_events(ewram: bytes, player_obj: int) -> int | None:
    """Locate gObjectEvents given the player's ObjectEvent address.

    The player's slot index i is unknown: A = P - i*0x24 is accepted iff all 16 slots are
    well-formed (active or removed with plausible coords, or cleared). Returns the unique A, else None.
    """
    base = EWRAM[0]
    found: list[int] = []
    for i in range(OBJ_SLOTS):
        a = player_obj - i * OBJ_SIZE
        aoff = a - base
        if aoff < 0 or aoff + OBJ_SLOTS * OBJ_SIZE > len(ewram):
            continue
        if all(_slot_ok(ewram, aoff + k * OBJ_SIZE) for k in range(OBJ_SLOTS)):
            found.append(a)
    return found[0] if len(found) == 1 else None


def _player_pos_from_symbols(c: EmuClient, out: Found) -> tuple[int, int]:
    ptr = struct.unpack("<I", c.read(out.symbols["gSaveBlock1Ptr"].addr, 4))[0]
    x, y = struct.unpack("<hh", c.read(ptr + out.symbols["sb1.pos"].addr, 4))
    return x, y


@dataclass
class _Dims:
    width: int
    height: int


def _header_dims(rom: RomImage, ewram: bytes, hdr: int) -> _Dims:
    layout_ptr = struct.unpack_from("<I", ewram, hdr - EWRAM[0])[0]
    return _Dims(rom.s32(layout_ptr), rom.s32(layout_ptr + 4))


def step_map(c: EmuClient, rom: RomImage, out: Found, ask: Ask | None = None) -> bool:
    """Find gBackupMapLayout + gMapHeader deterministically; deterministic, no prompts.

    With ``ask`` (full run) the result is re-checked across one warp; otherwise skipped.
    """
    snap = snapshot(c)
    iw, ew = snap[IWRAM[0]], snap[EWRAM[0]]
    triples = find_backup_layout(iw, EWRAM)
    matched: list[tuple[int, list[int]]] = []
    for t in triples:
        w, h = struct.unpack_from("<ii", iw, t - IWRAM[0])
        heads = find_map_header(ew, rom, w, h)
        if heads:
            matched.append((t, heads))
    if len(matched) != 1 or len(matched[0][1]) != 1:
        desc = (f"backup-layout candidates {[hex(t) for t in triples]}; "
                f"with header match {[(hex(t), [hex(a) for a in hs]) for t, hs in matched]}")
        for name in MAP_SYMBOLS:
            out.pending[name] = desc
        return False
    t, (hdr,) = matched[0]
    w, h = struct.unpack_from("<ii", iw, t - IWRAM[0])
    md = _header_dims(rom, ew, hdr)
    if ask is not None:
        ask("Walk through a door/warp and wait for the new map to load, then press Enter")
        c.advance(SETTLE_FRAMES)
        s2 = snapshot(c)
        w2, h2, _ = struct.unpack_from("<iiI", s2[IWRAM[0]], t - IWRAM[0])
        md2 = _header_dims(rom, s2[EWRAM[0]], hdr)
        if (w2, h2) != (md2.width + 15, md2.height + 14):
            for name in MAP_SYMBOLS:
                out.pending[name] = (f"warp re-check failed: grid {w2}x{h2} vs header "
                                     f"{md2.width}x{md2.height}")
            return False
        warp = f"re-checked across a warp: new grid {w2}x{h2} matches the new header"
    else:
        warp = "warp re-check skipped (--only path)"
    prior_b, prior_h = _vanilla("gBackupMapLayout"), _vanilla("gMapHeader")
    out.add("gBackupMapLayout", t, 12,
            f"IWRAM (w={w}, h={h}, ptr in EWRAM) = layout {md.width}x{md.height} + MAP_OFFSET margins "
            f"(+15, +14); 1 matching candidate of {len(triples)} triples",
            f"vanilla 0x{prior_b:08X}" if prior_b else "no vanilla prior")
    out.add("gMapHeader", hdr, MAP_HEADER_SIZE,
            f"u32 @0 is a ROM layout pointer with {md.width}x{md.height} (grid {w}x{h}), u32 @4 is a "
            f"ROM pointer; 1 candidate; {warp}",
            f"vanilla 0x{prior_h:08X}" if prior_h else "no vanilla prior")
    return True


def step_objects(c: EmuClient, out: Found, pos: tuple[int, int] | None = None) -> bool:
    """Find gObjectEvents from the player's position. No prompts."""
    px, py = pos if pos is not None else _player_pos_from_symbols(c, out)
    ew = snapshot(c, (EWRAM,))[EWRAM[0]]
    players = find_player_object(ew, px, py)
    arrays = {find_object_events(ew, q): q for q in players}   # array -> its player object
    if len(players) > 1:   # the player's own struct read 4 bytes late can pass too: keep those in a slot array
        arrays.pop(None, None)
    if len(arrays) != 1:
        for name in OBJECT_SYMBOLS:
            out.pending[name] = (f"player-object candidates for ({px},{py}) "
                                 f"{[hex(q) for q in players]}"
                                 + (f"; 16-slot arrays around them {[hex(b) for b in arrays]}" if players else ""))
        return False
    (a, p), = arrays.items()
    if a is None:
        for name in OBJECT_SYMBOLS:
            out.pending[name] = (f"player object at 0x{p:08X} found but no unique 16-slot "
                                 "array shape around it")
        return False
    slot = (p - a) // OBJ_SIZE
    followers, active = [], 0
    for i in range(OBJ_SLOTS):
        off = a - EWRAM[0] + i * OBJ_SIZE
        flags = struct.unpack_from("<I", ew, off)[0]
        if flags & 1:
            active += 1
            if ew[off + 8] == FOLLOWER_LOCAL_ID:
                followers.append(i)
    foll = f"follower slot (localId 0xFE) at {followers}" if followers else "no follower slot seen"
    prior_o = _vanilla("gObjectEvents")
    out.add("gObjectEvents", a, OBJ_SLOTS * OBJ_SIZE,
            f"player ObjectEvent (active+isPlayer, currentCoords ({px + MAP_OFFSET},{py + MAP_OFFSET})) "
            f"at 0x{p:08X} is slot {slot}; all 16 slots well-formed (active or cleared), unique "
            f"array; {active} active; {foll}",
            f"vanilla 0x{prior_o:08X}" if prior_o else "no vanilla prior")
    return True
