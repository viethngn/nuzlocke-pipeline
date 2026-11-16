"""RAM discovery toolkit: find a ROM hack's moved RAM addresses live through the bridge.

Pure helpers (snapshot/diff/find_*) work on ``dict[int, bytes]`` snapshots keyed by
region base address. The guided steps each take an ``EmuClient`` and an ``ask``
callable (prompt -> str) so they can be driven by fakes in tests.
"""

from __future__ import annotations

import struct
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.paths import rom_dir
from pipeline.rom.identify import identify
from pipeline.rom.profile import (
    Profile,
    Symbol,
    load_reference,
    make_fingerprint,
    save_profile,
)
from pipeline.rom.charmap import decode_text, encode_text
from pipeline.state.pokemon import PARTY_MON_SIZE, Mon, decode_party_mon
from pipeline.world.mapdata import MAP_HEADER_SIZE
from pipeline.world.rom_image import RomError, RomImage

EWRAM = (0x02000000, 0x40000)
IWRAM = (0x03000000, 0x8000)
EWRAM_IWRAM = (EWRAM, IWRAM)
ROM_RANGE = (0x08000000, 0x0A000000)
CHUNK = 0x1000

Snapshot = dict[int, bytes]
Ask = Callable[[str], str]


# -- pure helpers -------------------------------------------------------------
def snapshot(c: EmuClient, regions=EWRAM_IWRAM) -> Snapshot:
    ranges: list[tuple[int, int]] = []
    for base, size in regions:
        for off in range(0, size, CHUNK):
            ranges.append((base + off, min(CHUNK, size - off)))
    blobs = c.read_many(ranges)
    out: Snapshot = {}
    it = iter(blobs)
    for base, size in regions:
        parts = [next(it) for _ in range(0, size, CHUNK)]
        out[base] = b"".join(parts)
    return out


def _fmt(size: int, signed: bool) -> str:
    return {1: "b", 2: "h", 4: "i"}[size] if signed else {1: "B", 2: "H", 4: "I"}[size]


def diff_candidates(before: Snapshot, after: Snapshot, size: int, delta: int) -> set[int]:
    """Aligned addresses whose signed value changed by exactly ``delta``."""
    out: set[int] = set()
    for base, b in before.items():
        a = after.get(base)
        if a is None:
            continue
        n = min(len(a), len(b)) // size
        bw = struct.unpack_from(f"<{n}{_fmt(size, True)}", b)
        aw = struct.unpack_from(f"<{n}{_fmt(size, True)}", a)
        for i in range(n):
            if aw[i] - bw[i] == delta:
                out.add(base + i * size)
    return out


def _read(snap: Snapshot, addr: int, n: int) -> bytes | None:
    for base, data in snap.items():
        if base <= addr and addr + n <= base + len(data):
            return data[addr - base : addr - base + n]
    return None


def _valid_mon(raw: bytes, layout: str) -> bool:
    mon = decode_party_mon(raw, layout)
    return isinstance(mon, Mon) and mon.species != 0


def find_party(snap: Snapshot, layout: str, *, require_count: bool = True) -> list[int]:
    """Addresses of a party array.

    With ``require_count`` the byte at ``addr - 3`` is the party count (1..6) and every
    struct in [0, count) must decode. Without it (enemy party), the first struct must
    decode. Scans at 4-byte alignment.
    """
    found: list[int] = []
    for base, data in snap.items():
        for off in range(0, len(data) - PARTY_MON_SIZE + 1, 4):
            if require_count:
                if off < 3:
                    continue
                count = data[off - 3]
                if not 1 <= count <= 6:
                    continue
            else:
                count = 1
            if off + count * PARTY_MON_SIZE > len(data):
                continue
            if all(
                _valid_mon(data[off + i * PARTY_MON_SIZE : off + (i + 1) * PARTY_MON_SIZE], layout)
                for i in range(count)
            ):
                found.append(base + off)
    return sorted(found)


def find_pointers_to(snap: Snapshot, target_range: tuple[int, int]) -> list[int]:
    """Aligned u32 locations holding a value in [lo, hi)."""
    lo, hi = target_range
    out: list[int] = []
    for base, data in snap.items():
        n = len(data) // 4
        for i, v in enumerate(struct.unpack_from(f"<{n}I", data)):
            if lo <= v < hi:
                out.append(base + i * 4)
    return sorted(out)


# -- discovery state ----------------------------------------------------------
@dataclass
class Found:
    symbols: dict[str, Symbol] = field(default_factory=dict)
    mode_signatures: dict[str, int] = field(default_factory=dict)
    pending: dict[str, str] = field(default_factory=dict)   # symbol -> why it was not written

    def add(self, name: str, addr: int, size: int, *evidence: str) -> None:
        self.symbols[name] = Symbol(addr, size, list(evidence))


def _u32(snap: Snapshot, addr: int) -> int | None:
    raw = _read(snap, addr, 4)
    return None if raw is None else struct.unpack("<I", raw)[0]


def _vanilla(name: str) -> int | None:
    sym = load_reference("BPEE_vanilla").symbols.get(name)
    return sym.addr if sym else None


# -- movement ------------------------------------------------------------------
IDLE_FRAMES = 30
SETTLE_FRAMES = 20


def step_dir(c: EmuClient, direction: str) -> None:
    c.advance(IDLE_FRAMES)
    c.press([KeyPress(keys=(direction,), hold=16, release=6)])
    c.advance(SETTLE_FRAMES)


def _axis_pass(
    c: EmuClient, ask: Ask, fwd: str, back: str, regions=EWRAM_IWRAM
) -> set[int]:
    """Addresses that go +1 after ``fwd`` then -1 after ``back`` (retries once on a bump)."""
    for attempt in range(2):
        c.advance(IDLE_FRAMES)
        s0 = snapshot(c, regions)
        step_dir(c, fwd)
        s1 = snapshot(c, regions)
        step_dir(c, back)
        s2 = snapshot(c, regions)
        cands = diff_candidates(s0, s1, 2, +1) & diff_candidates(s1, s2, 2, -1)
        if cands:
            return cands
        if attempt == 0:
            ask(
                f"No change seen moving {fwd}/{back} (wall?). Move to an open spot with "
                "free tiles on all four sides, then press Enter"
            )
    return set()


def step_position(c: EmuClient, ask: Ask) -> tuple[list[int], list[int]]:
    """Returns (x candidates, y candidates). x: Right (+1) then Left (-1); y: Down then Up."""
    ask("Stand in the overworld with free space around you, then press Enter")
    xs = _axis_pass(c, ask, "Right", "Left")
    ys = _axis_pass(c, ask, "Down", "Up")
    return sorted(xs), sorted(ys)


def step_saveblock1(c: EmuClient, xs: list[int], ys: list[int], out: Found) -> int | None:
    """Pick the (x, y=x+2) pair that an IWRAM pointer points to; record SaveBlock1 symbols."""
    snap = snapshot(c, (IWRAM,))
    y_set = set(ys)
    pairs = [x for x in xs if x + 2 in y_set] or xs
    for x in pairs:
        # pointer to SaveBlock1 base; pos is at a small offset into the struct
        ptrs = find_pointers_to(snap, (x - 0x20, x + 1))
        if ptrs:
            ptr_addr = ptrs[0]
            base = _u32(snap, ptr_addr)
            pos_off = x - base
            prior = _vanilla("gSaveBlock1Ptr")
            out.add(
                "gSaveBlock1Ptr", ptr_addr, 4,
                f"IWRAM pointer to 0x{base:08X}, = player x addr 0x{x:08X} - {pos_off}",
                f"x candidates {[hex(v) for v in xs]}, y candidates {[hex(v) for v in ys]}",
                f"vanilla 0x{prior:08X}" if prior else "no vanilla prior",
            )
            out.add("sb1.pos", pos_off, 4,
                    f"x u16 at 0x{x:08X} +1 on Right, -1 on Left; y at x+2 on Down/Up")
            return base
    return None


def step_location(c: EmuClient, ask: Ask, out: Found) -> int | None:
    ptr = out.symbols["gSaveBlock1Ptr"].addr
    ask("Stand in front of a door (don't enter yet), then press Enter")
    c.advance(IDLE_FRAMES)
    base0 = struct.unpack("<I", c.read(ptr, 4))[0]
    before = c.read(base0, 0x100)
    ask("Walk through the door now and wait for the new map to finish loading, then press Enter")
    c.advance(SETTLE_FRAMES)
    base1 = struct.unpack("<I", c.read(ptr, 4))[0]
    after = c.read(base1, 0x100)
    # either map group or map number may change (warps inside one group change only the number)
    cands = [o for o in range(4, 0xFE) if before[o] != after[o] or before[o + 1] != after[o + 1]]
    if not cands:
        return None
    vanilla = _vanilla("sb1.location")
    off = vanilla if vanilla in cands else cands[0]
    reloc = (
        f"SaveBlock1 relocated 0x{base0:08X} -> 0x{base1:08X} across the warp"
        if base0 != base1 else f"SaveBlock1 did not move (0x{base0:08X})"
    )
    out.add(
        "sb1.location", off, 8,
        f"map group/num at SaveBlock1+0x{off:X} changed across warp "
        f"({before[off]},{before[off + 1]} -> {after[off]},{after[off + 1]})",
        reloc,
        f"all candidate offsets {[hex(o) for o in cands]}",
    )
    return off


# -- party ---------------------------------------------------------------------
def step_party(c: EmuClient, ask: Ask, layout: str, out: Found) -> int | None:
    snap = snapshot(c)
    cands = find_party(snap, layout)
    if not cands:
        return None
    prior = _vanilla("gPlayerParty") or 0
    addr = min(cands, key=lambda a: abs(a - prior))
    count = _read(snap, addr - 3, 1)[0]
    ans = ask(f"Found a party of {count} at 0x{addr:08X}. How many Pokemon are in your party?")
    if ans.strip() != str(count):
        return None
    mon = decode_party_mon(_read(snap, addr, PARTY_MON_SIZE), layout)
    ans = ask(
        f"Slot 1 decodes as species id {mon.species}, level {mon.level}, nickname "
        f"{mon.nickname!r}. Does that match your party screen? [y/n]"
    )
    if not ans.strip().lower().startswith("y"):
        return None
    ev = f"{len(cands)} candidate(s) {[hex(a) for a in cands]}; confirmed by user"
    out.add("gPlayerParty", addr, 6 * PARTY_MON_SIZE,
            f"{count} consecutive structs pass checksum; slot 1 species {mon.species} confirmed", ev)
    out.add("gPlayerPartyCount", addr - 3, 1,
            f"byte at party-3 equals {count}, matches the party screen")
    return addr


# -- battle --------------------------------------------------------------------
def pick_gmain(over: Snapshot, battle: Snapshot, prior: int) -> tuple[int, int, int] | None:
    """Return (gMain addr, overworld callback2, battle callback2) or None.

    struct Main (pokeemerald/expansion): callback1 @0, callback2 @4, savedCallback @8,
    vblankCallback @0xC, ..., vblankCounter2 @0x24. Requires callback2 and vblankCallback to
    be ROM pointers, callback2 to differ between the snapshots, and vblankCounter2 to have
    advanced (the battle snapshot is taken later). This rejects look-alike structs such as a
    window at gMain+4, whose "callback2" is really savedCallback. Closest to the prior wins.
    """
    iw_o, iw_b = over[IWRAM[0]], battle[IWRAM[0]]

    def is_rom(v: int) -> bool:
        return ROM_RANGE[0] <= v < ROM_RANGE[1]

    best: tuple[int, int, int] | None = None
    for off in range(0, len(iw_o) - 0x28, 4):
        c1o, c2o, _, vbo = struct.unpack_from("<4I", iw_o, off)
        c1b, c2b, _, vbb = struct.unpack_from("<4I", iw_b, off)
        if not (is_rom(c2o) and is_rom(c2b) and c2o != c2b):
            continue
        if not (is_rom(vbo) and is_rom(vbb)):
            continue
        if not ((c1o == 0 or is_rom(c1o)) and (c1b == 0 or is_rom(c1b))):
            continue
        n_o = struct.unpack_from("<I", iw_o, off + 0x24)[0]
        n_b = struct.unpack_from("<I", iw_b, off + 0x24)[0]
        if not 0 < n_b - n_o < 60 * 60 * 30:   # advanced, by under 30 minutes of frames
            continue
        addr = IWRAM[0] + off
        if best is None or abs(addr - prior) < abs(best[0] - prior):
            best = (addr, c2o, c2b)
    return best


def step_battle(c: EmuClient, ask: Ask, layout: str, player_party: int | None, out: Found):
    over = snapshot(c)
    ask("Start a wild battle now; wait until the FIGHT/BAG menu shows, then press Enter")
    bat1 = snapshot(c)
    g = pick_gmain(over, bat1, _vanilla("gMain") or IWRAM[0])
    if g:
        addr, cb_over, cb_bat = g
        out.add(
            "gMain", addr, 1084,
            f"callback1/2 + vblankCallback(+0xC) are ROM pointers and vblankCounter2(+0x24) advances at 0x{addr:08X}; callback2 "
            f"0x{cb_over:08X} (overworld) -> 0x{cb_bat:08X} (battle)",
        )
        out.mode_signatures["overworld"] = cb_over
        out.mode_signatures["battle"] = cb_bat
    # enemy party
    cands = [
        a for a in find_party(bat1, layout, require_count=False)
        if player_party is None or not (player_party <= a < player_party + 6 * PARTY_MON_SIZE)
    ]
    if cands:
        prior = (player_party or 0) + 0x258
        addr = min(cands, key=lambda a: abs(a - prior))
        mon = decode_party_mon(_read(bat1, addr, PARTY_MON_SIZE), layout)
        out.add("gEnemyParty", addr, 6 * PARTY_MON_SIZE,
                f"valid struct during battle (species {mon.species}, level {mon.level}), "
                f"outside gPlayerParty; candidates {[hex(a) for a in cands]}")
    ask("Finish or run from the battle so the game returns to the overworld, then press Enter")


def step_saveblock2(c: EmuClient, ask: Ask, out: Found) -> int | None:
    """gSaveBlock2Ptr = gSaveBlock1Ptr + 4 (vanilla); verified against the player name/TID."""
    ref = load_reference("BPEE_vanilla").symbols
    sb1_ptr = out.symbols["gSaveBlock1Ptr"].addr
    sb2_ptr_addr = sb1_ptr + 4
    ptr = struct.unpack("<I", c.read(sb2_ptr_addr, 4))[0]
    if not EWRAM[0] <= ptr < EWRAM[0] + EWRAM[1]:
        return None
    name = ask("What is your character's name?").strip()
    name_off = ref["sb2.playerName"].addr
    got = decode_text(c.read(ptr + name_off, 8))
    if got != name:
        return None
    tid = ask("Trainer ID from the trainer card (blank to skip)").strip()
    tid_off = ref["sb2.playerTrainerId"].addr
    out.add("gSaveBlock2Ptr", sb2_ptr_addr, 4,
            f"gSaveBlock1Ptr+4 holds EWRAM pointer 0x{ptr:08X}")
    out.add("sb2.playerName", name_off, 8,
            f"text at SaveBlock2+0x{name_off:X} decodes to {got!r}, matches typed name")
    if tid:
        val = struct.unpack("<H", c.read(ptr + tid_off, 2))[0]
        if val == int(tid):
            out.add("sb2.playerTrainerId", tid_off, 4,
                    f"u16 at SaveBlock2+0x{tid_off:X} = {val}, matches trainer card")
    return ptr


# -- map grid, map header, object events ----------------------------------------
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
    """'active' / 'cleared' if the 0x24-byte slot at ``off`` is well-formed, else None."""
    flags = struct.unpack_from("<I", ewram, off)[0]
    if flags & 1:   # active bit; flags is a little-endian u32 (live player bytes c1 80 01 00)
        x, y = struct.unpack_from("<hh", ewram, off + 0x10)
        return "active" if 0 <= x < 0x200 and 0 <= y < 0x200 else None
    if flags == 0 and ewram[off + 8: off + 11] == b"\xff\xff\xff":
        return "cleared"   # ClearObjectEvent: localId 0xFF, mapNum/mapGroup MAP_UNDEFINED
    return None


def find_object_events(ewram: bytes, player_obj: int) -> int | None:
    """Locate gObjectEvents given the player's ObjectEvent address.

    The player's slot index i is unknown: A = P - i*0x24 is accepted iff all 16 slots are
    well-formed (active with plausible coords, or cleared). Returns the unique A, else None.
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
    if len(players) != 1:
        for name in OBJECT_SYMBOLS:
            out.pending[name] = (f"player-object candidates for ({px},{py}) "
                                 f"{[hex(a) for a in players]}")
        return False
    p = players[0]
    a = find_object_events(ew, p)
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


# -- dialogue ---------------------------------------------------------------------
DIALOGUE_SYMBOLS = ("sLockFieldControls", "gStringVar4", "sMenu", "gWindows")
DIALOGUE_PRIORS = {"sLockFieldControls": 0x03000F2C, "gStringVar4": 0x02021FC4,
                   "sMenu": 0x0203CD90, "gWindows": 0x02020004}
PC_PHRASE = "booted up the PC"
TEXT_GAP = 40
WINDOW_BYTES = 12
WINDOW_COUNT = 32
GOOD_BG = {0, 1, 2, 3, 0xFF}
PICK_NEAR = 0x400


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
    separated from the runner-up; otherwise None (ambiguous)."""
    if len(cands) == 1:
        return cands[0]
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
    if pick is None:
        out.pending[name] = (f"{why}; " + (_fmt_cands(cands) if cands else "no candidates")
                             + f"; not unique/near vanilla 0x{prior:08X}")
        return None
    out.pending.pop(name, None)
    out.add(name, addr_of(pick), size, why, _fmt_cands(cands), f"vanilla prior 0x{prior:08X}")
    return pick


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
    for _ in range(2):
        if find_text_buffer(s1[EWRAM[0]], name):
            break
        tap("A", 60)            # message not up yet; the menu is not open, so A is safe
        s1 = snapshot(c)
    texts = find_text_buffer(s1[EWRAM[0]], name)
    # The message is up; one A opens the menu. If cursor detection then fails the menu may
    # still be closed, so ask before pressing A again, never blindly.
    cursors: list[int] = []
    for _ in range(3):
        tap("A", 30)
        s2 = snapshot(c)
        tap("Down", 10)
        s3 = snapshot(c)
        tap("Up", 10)
        s4 = snapshot(c)
        cursors = [a for a in find_menu_cursor(s2, s3, s4) if menu_struct_ok(s2, a)]
        if cursors:
            break
        reply = ask("Is the PC menu (ITEM STORAGE / MAILBOX / TURN OFF) open right now? [y/n]")
        if not reply.strip().lower().startswith("n"):
            break
    s5, locks = s4, []
    for i in range(6):          # B only: cancels the menu, never selects
        tap("B", 30)
        s5 = snapshot(c)
        locks = find_lock_byte([s0, s1, s2, s3, s4, s5])
        if locks and i >= 1:
            break

    ok_lock = _record(out, "sLockFieldControls", locks, 1,
                      "u8 0 before/after, 1 while the PC message and menu show") is not None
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


# -- orchestration -------------------------------------------------------------
PENDING_M2 = ["gObjectEvents", "gMapHeader", "gBackupMapLayout"]
PENDING_NOTES = {
    "gBattleTypeFlags": "pending \u2014 discover during first trainer battle "
    "(expect BATTLE_TYPE_TRAINER 0x8 set)",
}


M1_STEPS = ("position", "saveblock", "location", "saveblock2", "party", "battle")
ALL_STEPS = M1_STEPS + ("map", "objects", "dialogue")


def run_discovery(c: EmuClient, ask: Ask, layout: str, out: Found | None = None,
                  rom_path: Path | None = None, only: set[str] | None = None,
                  pos: tuple[int, int] | None = None) -> Found:
    """Run the discovery steps; ``only`` restricts to those names (default: all).

    map/objects need ``rom_path``. In a full run they follow the M1 steps and use the
    position recorded in ``out`` unless ``pos`` is given; with ``only`` the warp check is
    skipped so they never prompt.
    """
    out = out or Found()
    want = set(ALL_STEPS) if only is None else set(only)
    xs: list[int] = []
    ys: list[int] = []
    if "position" in want:
        xs, ys = step_position(c, ask)
    if "saveblock" in want and xs and ys:
        step_saveblock1(c, xs, ys, out)
    have_sb1 = "gSaveBlock1Ptr" in out.symbols
    if "location" in want and have_sb1:
        step_location(c, ask, out)
    if "saveblock2" in want and have_sb1:
        step_saveblock2(c, ask, out)
    party = None
    if "party" in want:
        party = step_party(c, ask, layout, out)
    elif "gPlayerParty" in out.symbols:
        party = out.symbols["gPlayerParty"].addr
    if "battle" in want:
        step_battle(c, ask, layout, party, out)
    if ("map" in want or "objects" in want) and rom_path is not None:
        rom = RomImage(rom_path)
        full = only is None
        if "map" in want:
            step_map(c, rom, out, ask if full else None)
        if "objects" in want and (pos is not None or (have_sb1 and "sb1.pos" in out.symbols)):
            step_objects(c, out, pos)
    if "dialogue" in want:
        step_dialogue(c, ask, out)
    return out


def merge_profile(existing: Profile | None, new: Profile, keep_verified: bool = False) -> Profile:
    if existing is None:
        return new
    symbols = dict(existing.symbols)
    symbols.update(new.symbols)
    sigs = dict(existing.mode_signatures)
    sigs.update(new.mode_signatures)
    return Profile(
        rom_id=new.rom_id, sha1=new.sha1, base=new.base, layout=new.layout,
        symbols=symbols, mode_signatures=sigs, fingerprint=new.fingerprint,
        hack_features=existing.hack_features,
        verified=existing.verified if keep_verified else False,
    )


def render_report(p: Profile) -> str:
    ref = load_reference("BPEE_vanilla")
    lines = [
        f"# Profile report: {p.rom_id}",
        "",
        f"base `{p.base}`, layout `{p.layout}`, verified: {p.verified}",
        "",
        "| symbol | address | vanilla | diff | evidence |",
        "|---|---|---|---|---|",
    ]
    for name, rs in ref.symbols.items():
        s = p.symbols.get(name)
        if s is None:
            note = PENDING_NOTES.get(name) or ("pending (M2)" if name in PENDING_M2 else "pending")
            lines.append(f"| {name} | {note} | 0x{rs.addr:08X} | | |")
            continue
        ev = "; ".join(s.evidence).replace("|", "/")
        lines.append(
            f"| {name} | 0x{s.addr:08X} | 0x{rs.addr:08X} | {s.addr - rs.addr:+#x} | {ev} |"
        )
    for name, s in p.symbols.items():
        if name not in ref.symbols:
            lines.append(f"| {name} | 0x{s.addr:08X} | | | {'; '.join(s.evidence)} |")
    if p.mode_signatures:
        lines += ["", "## Mode signatures (callback2)", ""]
        lines += [f"- {k}: 0x{v:08X}" for k, v in p.mode_signatures.items()]
    return "\n".join(lines) + "\n"


def discover(rom_id: str, layout: str = "expansion", ask: Ask = input,
             client: EmuClient | None = None, rom_path: Path | None = None,
             only: set[str] | None = None, out: Found | None = None) -> Profile:
    from pipeline.launch.launch import find_rom
    from pipeline.rom.profile import ProfileError, load_profile
    from pipeline.state.reader import read_state

    rom_path = rom_path or find_rom(rom_id)
    info = identify(rom_path)
    c = client or EmuClient()
    c.ping()
    try:
        existing = load_profile(rom_id)
    except ProfileError:
        existing = None
    out = out if out is not None else Found()
    pos = None
    if only is not None:
        if existing is None:
            raise ProfileError(f"--only needs an existing profile for {rom_id}")
        out.symbols = dict(existing.symbols)
        out.mode_signatures = dict(existing.mode_signatures)
        if "objects" in only and "position" not in only:
            st = read_state(c, existing)
            pos = (st.x, st.y)
    found = run_discovery(c, ask, layout, out, rom_path=rom_path, only=only, pos=pos)
    new = Profile(
        rom_id=rom_id, sha1=info.sha1, base="pokeemerald-expansion", layout=layout,
        symbols=found.symbols, mode_signatures=found.mode_signatures,
        fingerprint=make_fingerprint(rom_path), verified=False,
    )
    keep = only is not None and only <= {"map", "objects"}
    merged = merge_profile(existing, new, keep_verified=keep)
    save_profile(merged)
    (rom_dir(rom_id) / "profile_report.md").write_text(render_report(merged))
    return merged
