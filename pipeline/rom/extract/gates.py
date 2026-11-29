"""`--only rotating_gates`: the rotating-gate puzzles (turnstile gates that turn when the player pushes an arm),
found by their content, written as data for a walk planner that needs no ROM.

Engine tables (expansion 1.9.3 src/rotating_gate.c), searched by their bytes, each kept only when found once:
- the push ("rotation info") tables `sRotatingGate_RotationInfo{North,South,West,East}` (:493-523), 16 bytes each,
  indexed [y*4 + x] with x = dest.x - gate.x + 2, y = dest.y - gate.y + 2 (dest = the tile the player steps into,
  :961-981); byte = (rotation << 4) | (arm << 1) | long, rotation 1 anticlockwise, 2 clockwise; 0xFF none (:15-19);
- the swept tiles `sRotatingGate_ArmPositions{Clockwise,AntiClockwise}Rotation` (:527-533), 8 entries indexed
  arm*2 + long, relative to the gate tile; the 1.9.3 entry is a 2-byte Coords8, but the ROM code reads 4-byte entries
  (s8 x @0, s8 y @1, 2 zero bytes: `lsl #2`, `ldrsb [+0]`, `ldrsb [+1]`), so the bytes searched are 32 per table;
- the arm layout `sRotatingGate_ArmLayout[12][8]` (:537-618), per shape N0 N1 E0 E1 S0 S1 W0 W1 (shape ids L1..L4 =
  0..3, T1..T4 = 4..7, :25-121; orientation 0..3 = 0/90/180/270 degrees, :123-156).
Puzzles: `struct RotatingGatePuzzle {s16 x; s16 y; u8 shape; u8 orientation;}` (:182-188), 8 bytes with 2 zero
padding bytes, no end marker: the loaders pick the config by comparing the map key `ldrsh [gSaveBlock1Ptr + 4]`
(mapGroup | mapNum << 8) and store the gate count from a `mov #imm` (:620-639, inlined by the compiler).
Orientations: one byte per gate in the VAR_TEMP_0.. array, set to the config's on every map entry (:641-658, 933-940).
"""
from __future__ import annotations

import struct

from pipeline.world.rom_image import ROM_BASE

PUSH = {  # 1.9.3 :493-523, by direction
    "north": bytes.fromhex("ffffffff27261213ffffffffffffffff"),
    "south": bytes.fromhex("ffffffffffffffff17162223ffffffff"),
    "west": bytes.fromhex("ff11ffffff10ffffff24ffffff25ffff"),
    "east": bytes.fromhex("ffff21ffffff20ffffff14ffffff15ff"),
}
PUSH_ORDER = ["south", "north", "west", "east"]     # DIR_SOUTH 1 .. DIR_EAST 4 (include/constants/global.h): push[dir - 1]
SWEPT = {  # 1.9.3 :527-533 values, 4-byte ROM entries (see above)
    "swept_cw": [(0, -1), (1, -2), (0, 0), (1, 0), (-1, 0), (-1, 1), (-1, -1), (-2, -1)],
    "swept_acw": [(-1, -1), (-1, -2), (0, -1), (1, -1), (0, 0), (0, 1), (-1, 0), (-2, 0)],
}
ARM_LAYOUT = [  # 1.9.3 :537-618
    [1, 0, 1, 0, 0, 0, 0, 0], [1, 1, 1, 0, 0, 0, 0, 0], [1, 0, 1, 1, 0, 0, 0, 0], [1, 1, 1, 1, 0, 0, 0, 0],
    [1, 0, 1, 0, 1, 0, 0, 0], [1, 1, 1, 0, 1, 0, 0, 0], [1, 0, 1, 1, 1, 0, 0, 0], [1, 0, 1, 0, 1, 1, 0, 0],
    [1, 1, 1, 1, 1, 0, 0, 0], [1, 1, 1, 0, 1, 1, 0, 0], [1, 0, 1, 1, 1, 1, 0, 0], [1, 1, 1, 1, 1, 1, 0, 0],
]
ORIENTATION_VARS = {"var": 0x4000,  # VAR_TEMP_0; GetVarPointer(VAR_TEMP_0)[k] = orientation (1.9.3 :641-658)
                    "layout": "one byte per gate: gate k is var 0x4000 + k // 2, low byte when k is even, high byte "
                              "when odd; reset to the config's orientation on every map entry"}
POOL_REACH = 0x10       # words this near a literal count as its pool (CanRotate's and HasArm's pools)
CONFIG_POOL = 0x20      # config pointers sit this near a sRotatingGate_PuzzleConfig word in the loaders' pools
CODE_BACK = 0x200       # a loader's code lies within this many bytes before its pool
MAX_GATES = 64


def _swept_bytes(pairs) -> bytes:
    return b"".join(struct.pack("<bbxx", x, y) for x, y in pairs)


def _patterns() -> dict[str, bytes]:
    return {**{f"push_{d}": b for d, b in PUSH.items()}, **{k: _swept_bytes(v) for k, v in SWEPT.items()},
            "arm_layout": bytes(b for row in ARM_LAYOUT for b in row)}


def _hits(data: bytes, needle: bytes, align: int = 1) -> list[int]:
    out, i = [], data.find(needle)
    while i >= 0:
        if i % align == 0:
            out.append(i)
        i = data.find(needle, i + 1)
    return out


def find_gate_tables(rom) -> dict:
    """``{arm_layout, push, swept_cw, swept_acw, addrs, basis}``, or ``{"not_found": why}`` unless every table's
    1.9.3 bytes occur exactly once in the ROM. ``push`` is in DIR order (push[dir - 1], DIR_SOUTH 1 .. DIR_EAST 4)."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    addrs, bad = {}, []
    for name, pat in _patterns().items():
        h = _hits(data, pat)
        if len(h) != 1:
            bad.append(f"{name} found {len(h)} times")
        else:
            addrs[name] = ROM_BASE + h[0]
    if bad:
        return {"not_found": "; ".join(bad) + " (each table must occur exactly once)"}
    return {"arm_layout": ARM_LAYOUT, "push": [list(PUSH[d]) for d in PUSH_ORDER],
            "swept_cw": [list(p) for p in SWEPT["swept_cw"]], "swept_acw": [list(p) for p in SWEPT["swept_acw"]],
            "addrs": {k: f"0x{v:08X}" for k, v in addrs.items()},
            "basis": "expansion 1.9.3 rotating_gate.c tables, each found once by its bytes; push[dir - 1] for "
                     "DIR_SOUTH 1, NORTH 2, WEST 3, EAST 4, indexed [y*4 + x], x = dest.x - gate.x + 2, y = dest.y "
                     "- gate.y + 2; byte (rotation << 4) | (arm << 1) | long, rotation 1 anticlockwise, 2 clockwise, "
                     "0xFF none; swept_* [arm*2 + long] relative to the gate tile, checked against map collision "
                     "only; arm_layout[shape][arm*2 + long]; every puzzle uses these same tables"}


def _ewram(w: int) -> bool:
    return 0x02000000 <= w < 0x02040000


def _pool_words(rom, p: int, reach: int) -> list[int]:
    return [rom.u32(a) for a in range(p - reach, p + reach + 4, 4) if rom.contains(a, 4)]


def _loader_picks(rom, start: int, end: int, configs: set[int]) -> list[tuple[int, int, int, int]]:
    """(map key, config, count, ldr address) for each `ldr =config` in Thumb code [start, end) whose block starts at
    the target of a `beq` taken after `cmp <ldrsh value>, <constant>`, with one `mov #imm` (the count) in the block."""
    regs: dict[int, object] = {}
    cmp_const = None
    targets: dict[int, int] = {}       # beq target -> compared constant
    movs: list[tuple[int, int]] = []   # (address, imm)
    out = []
    for a in range(start, end, 2):
        h = rom.u16(a)
        was_cmp, cmp_now = cmp_const, None
        if h >> 11 == 0b00100:                              # mov rd, #imm
            regs[h >> 8 & 7] = h & 0xFF
            movs.append((a, h & 0xFF))
        elif h >> 11 == 0 and isinstance(regs.get(h >> 3 & 7), int):   # lsl rd, rm, #k
            regs[h & 7] = regs[h >> 3 & 7] << (h >> 6 & 31)
        elif h >> 11 == 0b01001:                            # ldr rd, [pc, #imm]
            lit = (a + 4 & ~3) + (h & 0xFF) * 4
            w = rom.u32(lit) if rom.contains(lit, 4) else None
            regs[h >> 8 & 7] = w
            if w in configs:
                t = max((t for t in targets if a - 8 <= t <= a), default=None)
                count = [i for m, i in movs if t is not None and t <= m < a]
                if t is not None and len(count) == 1:
                    out.append((targets[t], w, count[0], a))
        elif h >> 9 == 0b0101111:                           # ldrsh rd, [rn, rm]
            regs[h & 7] = "key"
        elif h >> 6 == 0b0100001010:                        # cmp rn, rm
            n, m = regs.get(h & 7), regs.get(h >> 3 & 7)
            cmp_now = m if n == "key" and isinstance(m, int) else n if m == "key" and isinstance(n, int) else None
        elif h >> 8 == 0xD0 and was_cmp is not None:        # beq
            targets[a + 4 + ((h & 0xFF ^ 0x80) - 0x80) * 2] = was_cmp
        cmp_const = cmp_now
    return out


def find_gate_puzzles(rom, tables: dict, maps) -> dict:
    """``{"puzzles": {"g.n": {...}}, "evidence": [...]}`` or ``{"not_found": why}``. The config word
    (sRotatingGate_PuzzleConfig) is the one EWRAM literal in every pool beside the arm layout's address; each pool
    holding it next to ROM pointers is a loader's: `_loader_picks` reads which map key loads which config with which
    count. Kept only when every loader agrees, each map exists, and every entry is a well-formed gate on its map."""
    if "not_found" in tables:
        return {"not_found": f"gate tables: {tables['not_found']}"}
    data = rom.bytes_at(ROM_BASE, len(rom))
    layout_refs = _hits(data, struct.pack("<I", int(tables["addrs"]["arm_layout"], 16)), 4)
    words = [{w for w in _pool_words(rom, ROM_BASE + p, POOL_REACH) if _ewram(w)} for p in layout_refs]
    common = set.intersection(*words) if words else set()
    if len(common) != 1:
        return {"not_found": f"{len(layout_refs)} literal(s) of the arm layout share {len(common)} EWRAM words "
                             f"{sorted(hex(w) for w in common)}, need exactly 1 (the puzzle-config pointer)"}
    word = common.pop()
    picks = {}
    for p in _hits(data, struct.pack("<I", word), 4):
        p += ROM_BASE
        configs = {w for w in _pool_words(rom, p, CONFIG_POOL) if rom.contains(w, 8) and w % 4 == 0}
        picks |= {a: (key, cfg, n) for key, cfg, n, a in _loader_picks(rom, max(ROM_BASE, p - CODE_BACK), p, configs)}
    by_map: dict[int, set] = {}
    for key, cfg, count in picks.values():
        by_map.setdefault(key, set()).add((cfg, count))
    where = (f"config word 0x{word:08X} (the one EWRAM literal beside the arm layout's {len(layout_refs)} "
             f"literals); {len(picks)} loader pick(s) at {', '.join(f'0x{a:08X}' for a in sorted(picks))}")
    if not by_map:
        return {"not_found": f"{where}: no `cmp map key; beq; mov #count; ldr =config` found"}
    if any(len(v) != 1 for v in by_map.values()) or len({c for v in by_map.values() for c, _n in v}) != len(by_map):
        return {"not_found": f"{where}: loaders disagree {({hex(k): sorted(v) for k, v in by_map.items()})}"}
    dims = {f"{m.group}.{m.num}": (rom.s32(rom.u32(m.header_addr)), rom.s32(rom.u32(m.header_addr) + 4))
            for m in maps}
    puzzles, refused = {}, []
    for key, ((cfg, count),) in sorted(by_map.items()):
        mid = f"{key & 0xFF}.{key >> 8}"
        if mid not in dims or not 0 < count <= MAX_GATES or not rom.contains(cfg, 8 * count):
            refused.append(f"key 0x{key:04X} -> map {mid}, {count} gates at 0x{cfg:08X}: no such map or bad count")
            continue
        w, h = dims[mid]
        gates = [struct.unpack_from("<hhBBH", rom.bytes_at(cfg + 8 * i, 8)) for i in range(count)]
        bad = [i for i, (x, y, s, o, pad) in enumerate(gates)
               if pad or s >= len(tables["arm_layout"]) or o > 3 or not (0 <= x < w and 0 <= y < h)]
        if bad:     # a dropped gate would shift every later gate's orientation byte: refuse the puzzle
            refused.append(f"map {mid} config 0x{cfg:08X}: gate(s) {bad} not a gate inside the {w}x{h} map")
            continue
        puzzles[mid] = {"gates": [{"at": [x, y], "shape": s, "orientation": o} for x, y, s, o, _p in gates],
                        "orientation_vars": ORIENTATION_VARS, "config": f"0x{cfg:08X}", "map_key": f"0x{key:04X}"}
    return {"puzzles": puzzles, "refused": refused, "evidence": [where] + [
        f"map key 0x{int(p['map_key'], 16):04X} (group | num << 8) -> {m}: {len(p['gates'])} gates at {p['config']}"
        for m, p in puzzles.items()]}


def step_rotating_gates(ctx) -> None:
    from pipeline.rom.extract.output import write_json

    tables = find_gate_tables(ctx.rom)
    got = find_gate_puzzles(ctx.rom, tables, ctx.data["maps"])
    ok = "not_found" not in got
    ctx.report.check("rotating gate tables and puzzles found by content", ok,
                     "; ".join(got["evidence"] + got["refused"]) if ok else f"{got['not_found']}; no "
                     "rotating_gates.json written")
    if ok:
        write_json(ctx.rom_id, "rotating_gates", {"tables": tables, "puzzles": got["puzzles"]})
