"""M1 discovery steps: position, SaveBlock1/2, location, party, battle (gMain, gEnemyParty)."""

from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.discover.core import (
    EWRAM, EWRAM_IWRAM, IDLE_FRAMES, IWRAM, ROM_RANGE, SETTLE_FRAMES, Ask, Found, Snapshot,
    _read, _u32, _valid_mon, _vanilla, clear_winner, diff_candidates, find_party, find_pointers_to, literal_offsets,
    snapshot, step_dir, uses_text,
)
from pipeline.rom.extract.battle_script import FN_REACH, _handler_reads
from pipeline.rom.profile import load_reference
from pipeline.state.pokemon import PARTY_MON_SIZE, decode_party_mon
from pipeline.world.rom_image import ROM_BASE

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


def save_block1_priors(profile) -> dict:
    """The engine layout's SaveBlock1 offsets (with the ROM's patch: H&S's u16 saveVersion moves pos to 4 and location
    to 8) on 1.15.2 on, as discovery's expected values; {} otherwise (the vanilla reference's priors)."""
    from pipeline.rom.layout import load_layout
    from pipeline.rom.tables import from_layout
    return load_layout(profile).structs.get("save_block1") or {} if profile is not None and from_layout(profile) else {}


def step_saveblock1(c: EmuClient, xs: list[int], ys: list[int], out: Found, pos_prior: int | None = None) -> int | None:
    """Pick the (x, y=x+2) pair that an IWRAM pointer points to; record SaveBlock1 symbols. `pos_prior`: the layout's
    SaveBlock1.pos, preferred among the pointers when one gives it."""
    snap = snapshot(c, (IWRAM,))
    y_set = set(ys)
    pairs = [x for x in xs if x + 2 in y_set] or xs
    for x in pairs:
        # pointer to SaveBlock1 base; pos is at a small offset into the struct
        ptrs = find_pointers_to(snap, (x - 0x20, x + 1))
        if ptrs:
            ptr_addr = next((p for p in ptrs if x - _u32(snap, p) == pos_prior), ptrs[0])
            base = _u32(snap, ptr_addr)
            pos_off = x - base
            prior = _vanilla("gSaveBlock1Ptr")
            out.add(
                "gSaveBlock1Ptr", ptr_addr, 4,
                f"IWRAM pointer to 0x{base:08X}, = player x addr 0x{x:08X} - {pos_off}",
                f"x candidates {[hex(v) for v in xs]}, y candidates {[hex(v) for v in ys]}",
                f"vanilla 0x{prior:08X}" if prior else "no vanilla prior",
                *([f"layout SaveBlock1.pos {pos_prior}" + (" (matched)" if pos_off == pos_prior else " (not matched)")]
                  if pos_prior is not None else []),
            )
            out.add("sb1.pos", pos_off, 4,
                    f"x u16 at 0x{x:08X} +1 on Right, -1 on Left; y at x+2 on Down/Up")
            return base
    return None


def step_location(c: EmuClient, ask: Ask, out: Found, prior: int | None = None) -> int | None:
    """`prior`: the layout's SaveBlock1.location (save_block1_priors), else the vanilla reference's."""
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
    vanilla = prior if prior is not None else _vanilla("sb1.location")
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
def _rom_uses(data: bytes, cands: list[int]) -> dict[int, int]:
    """How many code literals hold each candidate address: copies of a struct in RAM have few or none."""
    return {a: sum(1 for _ in literal_offsets(data, a)) for a in cands}


def _functions_using(data: bytes, addr: int) -> set[int]:
    """ROM offsets of the functions (their `push {.., lr}`) that load the literal ``addr``."""
    fns = set()
    for lit in literal_offsets(data, addr):
        for a in range(max(0, lit - 0x400), lit, 2):        # ldr rd, [pc, #imm] reaches 0x3FC bytes ahead
            if data[a + 1] >> 3 == 0x09 and ((a + 4) & ~3) + data[a] * 4 == lit:
                fns.add(next((p for p in range(a, max(0, a - FN_REACH), -2) if data[p + 1] == 0xB5), None))
    return fns - {None}


def find_party_by_code(snap: Snapshot, layout: str, rom) -> tuple[int, int, int, str, str] | str:
    """(party, count byte, count, why the party, why the byte) for a build that keeps the count away from party-3, or
    why there is none. The party: the EWRAM struct the ROM's code names most. The count: a byte some function writes
    while naming no other RAM but the party (CalculatePlayerPartyCount), whose value is the number of valid structs."""
    ewram = {EWRAM[0]: snap[EWRAM[0]]}
    data = rom.bytes_at(ROM_BASE, len(rom))
    uses = _rom_uses(data, find_party(ewram, layout, require_count=False))
    party = clear_winner(uses)
    if party is None:
        return f"no party has its count at party-3 and no struct leads in ROM literals: {uses_text(uses)}"
    count = 0
    while count < 6 and (raw := _read(ewram, party + count * PARTY_MON_SIZE, PARTY_MON_SIZE)) \
            and _valid_mon(raw, layout):
        count += 1
    writers: dict[int, int] = {}        # byte -> functions that name the party and write it
    alone = set()
    for fn in _functions_using(data, party):
        lits, _reads, writes = _handler_reads(rom, ROM_BASE + fn)
        ram = {w for w in lits if w is not None and any(b <= w < b + n for b, n in EWRAM_IWRAM)}
        for b in {w + k for w, k in writes}:
            writers[b] = writers.get(b, 0) + 1
            if ram == {party, b}:
                alone.add(b)
    fits = {b: writers[b] for b in alone if _read(ewram, b, 1) == bytes([count])
            and not party <= b < party + 6 * PARTY_MON_SIZE}
    byte = clear_winner(fits)
    if byte is None:
        return (f"party 0x{party:08X} ({count} valid struct(s)) has no clear count byte: bytes holding {count} written by "
                f"a function that names only them and the party: {uses_text(fits)}")
    return (party, byte, count, f"most ROM literals of the valid structs: {uses_text(uses)}",
            f"byte equals {count}, the valid structs in a row, matches the party screen; a ROM function names only it and "
            f"the party and writes it (functions naming the party that write it: {uses_text(fits)})")


def step_party(c: EmuClient, ask: Ask, layout: str, out: Found, rom=None) -> int | None:
    snap = snapshot(c)
    cands = find_party(snap, layout)
    if cands:
        prior = _vanilla("gPlayerParty") or 0
        addr = min(cands, key=lambda a: abs(a - prior))
        count_addr, count = addr - 3, _read(snap, addr - 3, 1)[0]
        why = f"{len(cands)} candidate(s) {[hex(a) for a in cands]}"
        count_why = f"byte at party-3 equals {count}, matches the party screen"
    else:
        got = find_party_by_code(snap, layout, rom) if rom is not None else \
            "no party has its count at party-3, and finding the count elsewhere needs the ROM"
        if isinstance(got, str):
            out.pending["gPlayerParty"] = got
            return None
        addr, count_addr, count, why, count_why = got
    ans = ask(f"Found a party of {count} at 0x{addr:08X}. How many Pokemon are in your party?")
    if ans.strip() != str(count):
        out.pending["gPlayerParty"] = f"0x{addr:08X} holds a party of {count}, but the answer was {ans.strip()!r}"
        return None
    mon = decode_party_mon(_read(snap, addr, PARTY_MON_SIZE), layout)
    ans = ask(
        f"Slot 1 decodes as species id {mon.species}, level {mon.level}, nickname "
        f"{mon.nickname!r}. Does that match your party screen? [y/n]"
    )
    if not ans.strip().lower().startswith("y"):
        out.pending["gPlayerParty"] = (f"slot 1 at 0x{addr:08X} (species {mon.species}, level {mon.level}) does not match "
                                       "the party screen")
        return None
    out.add("gPlayerParty", addr, 6 * PARTY_MON_SIZE,
            f"{count} consecutive structs pass checksum; slot 1 species {mon.species} confirmed",
            f"{why}; confirmed by user")
    out.add("gPlayerPartyCount", count_addr, 1, count_why)
    return addr


# -- battle --------------------------------------------------------------------
def gmain_matches(over: Snapshot, battle: Snapshot) -> dict[int, tuple[int, int]]:
    """{address: (overworld callback2, battle callback2)} of the IWRAM structs shaped like gMain.

    struct Main (pokeemerald/expansion): callback1 @0, callback2 @4, savedCallback @8,
    vblankCallback @0xC, ..., vblankCounter2 @0x24. Requires callback2 and vblankCallback to
    be ROM pointers, callback2 to differ between the snapshots, and vblankCounter2 to have
    advanced (the battle snapshot is taken later). This rejects look-alike structs such as a
    window at gMain+4, whose "callback2" is really savedCallback.
    """
    iw_o, iw_b = over[IWRAM[0]], battle[IWRAM[0]]

    def is_rom(v: int) -> bool:
        return ROM_RANGE[0] <= v < ROM_RANGE[1]

    out: dict[int, tuple[int, int]] = {}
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
        out[IWRAM[0] + off] = (c2o, c2b)
    return out


def pick_gmain(over: Snapshot, battle: Snapshot, prior: int) -> tuple[int, int, int] | None:
    """(gMain addr, overworld callback2, battle callback2) of the match closest to ``prior``, or None: the rule when
    there is no ROM to count literals in."""
    fits = gmain_matches(over, battle)
    return min(((a, *cbs) for a, cbs in fits.items()), key=lambda g: abs(g[0] - prior), default=None)


def step_battle(c: EmuClient, ask: Ask, layout: str, player_party: int | None, out: Found, rom=None,
                recorded: int | None = None):
    """`recorded`: the profile's gMain; a match the code names less often does not replace it."""
    over = snapshot(c)
    ask("Start a wild battle now; wait until the FIGHT/BAG menu shows, then press Enter")
    bat1 = snapshot(c)
    if rom is None:
        g, why = pick_gmain(over, bat1, _vanilla("gMain") or IWRAM[0]), "closest to the vanilla address"
    else:
        fits = gmain_matches(over, bat1)
        uses = _rom_uses(rom.bytes_at(ROM_BASE, len(rom)), sorted({*fits, *([recorded] if fits and recorded else [])}))
        a = clear_winner(uses)
        g, why = (a, *fits[a]) if a in fits else None, f"most ROM literals of the matches: {uses_text(uses)}"
    if g:
        addr, cb_over, cb_bat = g
        out.add(
            "gMain", addr, 1084,
            f"callback1/2 + vblankCallback(+0xC) are ROM pointers and vblankCounter2(+0x24) advances at 0x{addr:08X}; callback2 "
            f"0x{cb_over:08X} (overworld) -> 0x{cb_bat:08X} (battle)", why,
        )
        out.mode_signatures["overworld"] = cb_over
        out.mode_signatures["battle"] = cb_bat
    elif rom is not None and fits:
        out.pending["gMain"] = (f"no gMain-shaped struct leads in ROM literals: {uses_text(uses)}"
                                + (f"; kept the recorded 0x{recorded:08X}" if recorded else ""))
    else:
        out.pending["gMain"] = "no IWRAM struct changed its callback2 between the overworld and the battle"
    # enemy party: many structs decode in a battle (save-block copy, backups), the code names the real one
    addr = None
    if player_party is None or rom is None:     # the player's own party would lead in ROM literals
        out.pending["gEnemyParty"] = "needs gPlayerParty (run party) and the ROM"
    else:
        uses = _rom_uses(rom.bytes_at(ROM_BASE, len(rom)), [
            a for a in find_party(bat1, layout, require_count=False)
            if not (player_party <= a < player_party + 6 * PARTY_MON_SIZE)])
        addr = clear_winner(uses)
        if addr is None:
            out.pending["gEnemyParty"] = f"no valid struct outside gPlayerParty leads in ROM literals: {uses_text(uses)}"
    if addr is not None:
        mon = decode_party_mon(_read(bat1, addr, PARTY_MON_SIZE), layout)
        out.add("gEnemyParty", addr, 6 * PARTY_MON_SIZE,
                f"valid struct during battle (species {mon.species}, level {mon.level}), "
                f"outside gPlayerParty; most ROM literals of the candidates: {uses_text(uses)}")
    ask("Finish or run from the battle so the game returns to the overworld, then press Enter")


def step_saveblock2(c: EmuClient, ask: Ask, out: Found) -> int | None:
    """gSaveBlock2Ptr = gSaveBlock1Ptr + 4 (vanilla) or - 4 (the linker's choice); verified against the player
    name, gender (0 boy, 1 girl) and TID."""
    ref = load_reference("BPEE_vanilla").symbols
    sb1_ptr = out.symbols["gSaveBlock1Ptr"].addr
    ptrs = {off: struct.unpack("<I", c.read(sb1_ptr + off, 4))[0] for off in (4, -4)}
    ptrs = {off: p for off, p in ptrs.items() if EWRAM[0] <= p < EWRAM[0] + EWRAM[1]}
    if not ptrs:
        out.pending["gSaveBlock2Ptr"] = f"neither word beside gSaveBlock1Ptr (0x{sb1_ptr:08X} +4, -4) is an EWRAM pointer"
        return None
    name = ask("What is your character's name?").strip()
    name_off = ref["sb2.playerName"].addr
    names = {off: decode_text(c.read(p + name_off, 8)) for off, p in ptrs.items()}
    off = next((o for o, n in names.items() if name and n == name), None)
    if off is None:
        out.pending["gSaveBlock2Ptr"] = f"no name beside gSaveBlock1Ptr reads as the typed {name!r}: " + ", ".join(
            f"{o:+d} reads {n!r}" for o, n in names.items())
        return None
    ptr, got = ptrs[off], names[off]
    gender = {"boy": 0, "girl": 1}.get(ask("Is your character a boy or a girl? (blank to skip)").strip().lower())
    tid = "".join(ask("Trainer ID from the trainer card (blank to skip)").split())
    if not (tid.isdecimal() and int(tid) <= 0xFFFF):  # a typo ("ID 12345", "0x3039") counts as a blank answer
        tid = ""
    tid_off = ref["sb2.playerTrainerId"].addr
    out.add("gSaveBlock2Ptr", sb1_ptr + off, 4,
            f"gSaveBlock1Ptr{off:+d} holds EWRAM pointer 0x{ptr:08X}")
    out.add("sb2.playerName", name_off, 8,
            f"text at SaveBlock2+0x{name_off:X} decodes to {got!r}, matches typed name")
    gender_off = ref["sb2.playerGender"].addr
    if gender is not None and c.read(ptr + gender_off, 1)[0] == gender:
        out.add("sb2.playerGender", gender_off, 1,
                f"byte at SaveBlock2+0x{gender_off:X} = {gender}, matches the answered gender")
    if tid:
        val = struct.unpack("<H", c.read(ptr + tid_off, 2))[0]
        if val == int(tid):
            out.add("sb2.playerTrainerId", tid_off, 4,
                    f"u16 at SaveBlock2+0x{tid_off:X} = {val}, matches trainer card")
    return ptr

