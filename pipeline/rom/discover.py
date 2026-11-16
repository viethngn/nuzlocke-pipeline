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
from pipeline.rom.charmap import decode_text
from pipeline.state.pokemon import PARTY_MON_SIZE, Mon, decode_party_mon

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


# -- orchestration -------------------------------------------------------------
PENDING_M2 = ["gObjectEvents", "gMapHeader", "gBackupMapLayout"]
PENDING_NOTES = {
    "gBattleTypeFlags": "pending \u2014 discover during first trainer battle "
    "(expect BATTLE_TYPE_TRAINER 0x8 set)",
}


def run_discovery(c: EmuClient, ask: Ask, layout: str, out: Found | None = None) -> Found:
    out = out or Found()
    xs, ys = step_position(c, ask)
    if xs and ys and step_saveblock1(c, xs, ys, out) is not None:
        step_location(c, ask, out)
        step_saveblock2(c, ask, out)
    party = step_party(c, ask, layout, out)
    step_battle(c, ask, layout, party, out)
    return out


def merge_profile(existing: Profile | None, new: Profile) -> Profile:
    if existing is None:
        return new
    symbols = dict(existing.symbols)
    symbols.update(new.symbols)
    sigs = dict(existing.mode_signatures)
    sigs.update(new.mode_signatures)
    return Profile(
        rom_id=new.rom_id, sha1=new.sha1, base=new.base, layout=new.layout,
        symbols=symbols, mode_signatures=sigs, fingerprint=new.fingerprint,
        hack_features=existing.hack_features, verified=False,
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
             client: EmuClient | None = None, rom_path: Path | None = None) -> Profile:
    from pipeline.launch.launch import find_rom
    from pipeline.rom.profile import ProfileError, load_profile

    rom_path = rom_path or find_rom(rom_id)
    info = identify(rom_path)
    c = client or EmuClient()
    c.ping()
    found = run_discovery(c, ask, layout)
    new = Profile(
        rom_id=rom_id, sha1=info.sha1, base="pokeemerald-expansion", layout=layout,
        symbols=found.symbols, mode_signatures=found.mode_signatures,
        fingerprint=make_fingerprint(rom_path), verified=False,
    )
    try:
        existing = load_profile(rom_id)
    except ProfileError:
        existing = None
    merged = merge_profile(existing, new)
    save_profile(merged)
    (rom_dir(rom_id) / "profile_report.md").write_text(render_report(merged))
    return merged
