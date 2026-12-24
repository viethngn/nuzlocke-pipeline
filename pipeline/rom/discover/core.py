"""Discovery core: snapshots, pure finders, Found, profile merge and report.

Pure helpers work on ``dict[int, bytes]`` snapshots keyed by region base address. The
guided steps (m1, map, dialogue, battle) each take an ``EmuClient`` and an ``ask``
callable (prompt -> str) so they can be driven by fakes in tests.
"""

from __future__ import annotations

import struct
from collections.abc import Callable
from dataclasses import dataclass, field

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.profile import Profile, Symbol, load_reference
from pipeline.rom.charmap import decode_text, encode_text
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


def literal_offsets(data: bytes, value: int):
    """ROM offsets of the 4-aligned u32s that equal ``value`` (code literal-pool references), in order."""
    pat = struct.pack("<I", value)
    i = data.find(pat)
    while i != -1:
        if i % 4 == 0:
            yield i
        i = data.find(pat, i + 1)


CLEAR_LEAD = 1.5    # the most used address must have this many times the runner-up's uses


def clear_winner(uses: dict[int, int]) -> int | None:
    """The address used most, or None when none is used or the runner-up comes close."""
    best, *rest = sorted(uses, key=uses.get, reverse=True) or [None]
    ok = best is not None and uses[best] and (not rest or uses[best] >= CLEAR_LEAD * uses[rest[0]])
    return best if ok else None


def uses_text(uses: dict[int, int]) -> str:
    return ", ".join(f"0x{a:08X} x{n}" for a, n in sorted(uses.items(), key=lambda t: -t[1])[:8]) or "none"


# -- discovery state ----------------------------------------------------------
@dataclass
class Found:
    symbols: dict[str, Symbol] = field(default_factory=dict)
    mode_signatures: dict[str, int] = field(default_factory=dict)
    pending: dict[str, str] = field(default_factory=dict)   # symbol -> why it was not written
    layouts: dict = field(default_factory=dict)             # struct name -> {field: offset}
    battle_signatures: dict[str, int] = field(default_factory=dict)
    mechanics: dict = field(default_factory=dict)           # e.g. badge_flags, from the flags step
    skipped: dict[str, str] = field(default_factory=dict)   # step -> why it does not apply to this ROM
    sha1: str = ""                                           # the ROM's; pret symbols break ties when known (D-361)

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



# -- orchestration -------------------------------------------------------------
M1_STEPS = ("position", "saveblock", "location", "saveblock2", "party", "battle")
# bag and storage are pure RAM reads (no key press, no question), so a full run includes them; they follow the
# steps they need (saveblock, saveblock2, party) and stay pending until battle_bag has found the balls pocket.
# field_menus is self-driving too (no question): START/B and A on text-matched entries only, from the overworld.
ALL_STEPS = M1_STEPS + ("map", "objects", "dialogue", "bag", "storage", "field_menus")
# Run only through ``--only``; never part of a default full run.
EXTRA_STEPS = ("battle_ram", "battle_bag", "battle_doubles", "trainer", "learn_move", "conditions", "flags", "pc_storage", "naming_screen", "mart",
               "battle_text_wait", "egg_hatch", "run_state", "load_map", "title", "pokenav", "battle_turn", "battle_flag", "hm_unlearned",
               "clock")
# Steps that press keys or walk the player: refused while a real run is active (`discover` checks).
PRESSING_STEPS = frozenset({"position", "dialogue", "field_menus", "battle_ram", "battle_bag", "battle_doubles",
                            "learn_move", "pc_storage", "naming_screen", "mart", "run_state", "hm_unlearned",
                            "load_map"})
PENDING_M2 = ["gObjectEvents", "gMapHeader", "gBackupMapLayout"]
PENDING_NOTES = {
    "gBattleTypeFlags": "pending \u2014 discover during first trainer battle "
    "(expect BATTLE_TYPE_TRAINER 0x8 set)",
}


def _confirmed(entry) -> bool:
    return isinstance(entry, dict) and entry.get("named_by") == "contents"


def merge_profile(existing: Profile | None, new: Profile, keep_verified: bool = False) -> Profile:
    """Existing profile plus what this run found. New-side values win for keys on both sides;
    every field discovery does not produce (rom_tables, hack_features, mechanics...) is kept."""
    if existing is None:
        return new

    def both(a: dict, b: dict) -> dict:
        return {**a, **b}

    def layouts_both(a: dict, b: dict) -> dict:
        """One level deeper than `both`: a re-run of bag/storage keeps sub-fields it did not find, and a
        pocket confirmed by contents is never replaced by one that is not."""
        out = dict(a)
        for name, nv in b.items():
            ov = a.get(name)
            if not (isinstance(ov, dict) and isinstance(nv, dict)):
                out[name] = nv
                continue
            merged = {**ov, **nv}
            for k, n_sub in nv.items():
                o_sub = ov.get(k)
                if isinstance(o_sub, dict) and isinstance(n_sub, dict):  # e.g. Bag.pockets: pocket -> entry
                    merged[k] = {**o_sub, **{p: (o_sub[p] if p in o_sub and _confirmed(o_sub[p]) and not _confirmed(e)
                                                 else e) for p, e in n_sub.items()}}
            out[name] = merged
        return out

    return Profile(
        rom_id=new.rom_id, sha1=new.sha1, base=new.base, layout=new.layout,
        symbols=both(existing.symbols, new.symbols),
        mode_signatures=both(existing.mode_signatures, new.mode_signatures),
        fingerprint=new.fingerprint,
        hack_features=both(existing.hack_features, new.hack_features),
        rom_tables=both(existing.rom_tables, new.rom_tables),
        layouts=layouts_both(existing.layouts, new.layouts),
        battle_signatures=both(existing.battle_signatures, new.battle_signatures),
        mechanics=both(existing.mechanics, new.mechanics),
        verified=existing.verified if keep_verified else False,
        area_order=existing.area_order,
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
            bit = f" mask 0x{s.mask:02X}" if s.mask is not None else ""
            lines.append(f"| {name} | 0x{s.addr:08X}{bit} | | | {'; '.join(s.evidence)} |")
    if p.mode_signatures:
        lines += ["", "## Mode signatures (callback2)", ""]
        lines += [f"- {k}: 0x{v:08X}" for k, v in p.mode_signatures.items()]
    if p.battle_signatures:
        lines += ["", "## Battle signatures (gBattlerControllerFuncs[0])", ""]
        lines += [f"- {k}: 0x{v:08X}" for k, v in p.battle_signatures.items()]
    for name, offs in p.layouts.items():
        if isinstance(offs, dict) and not name.endswith(".evidence"):
            ev = p.layouts.get(f"{name}.evidence", {})
            lines += ["", f"## Layout {name}", ""]
            lines += [f"- {k}: +0x{v:X}" + (f" ({ev[k]})" if k in ev else "")
                      for k, v in sorted(((k, v) for k, v in offs.items() if isinstance(v, int) and not isinstance(v, bool)), key=lambda kv: kv[1])]
            for k, v in offs.items():           # flags and text lists
                if isinstance(v, bool):
                    lines.append(f"- {k}: {str(v).lower()}" + (f" ({ev[k]})" if k in ev else ""))
                elif isinstance(v, list):
                    lines.append(f"- {k}: " + ", ".join(repr(x) for x in v))
            for k, v in offs.items():           # nested entries, e.g. Bag.pockets {name: {offset, slots, evidence}}
                if isinstance(v, dict):
                    for pk, rec in v.items():
                        if isinstance(rec, dict) and "offset" in rec and "slots" in rec:
                            lines.append(f"- {k}.{pk}: SaveBlock1+0x{rec['offset']:X}, {rec['slots']} slots"
                                         + (f" ({'; '.join(rec['evidence'])})" if rec.get("evidence") else ""))
                        else:                   # plain values (PCStorage.areas) and lists (PCStorage.pc_menu)
                            lines.append(f"- {k}.{pk}: {rec!r}")
    return "\n".join(lines) + "\n"
