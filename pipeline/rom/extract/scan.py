"""Map-script scan: per map, the trainer battles, item balls, hidden items, NPC gifts, shops,
gift/static Pokemon and badges reachable from its events and map scripts.

Struct layouts: pokeemerald-expansion 1.9.3 (MapEvents, ObjectEventTemplate, CoordEvent, BgEvent,
map-script table); the object/coord/bg layouts were confirmed on decoded Seaglass values.
"""
from __future__ import annotations

import re
import struct
from collections import Counter

from pipeline.battle.state import BOOST_KEYS
from pipeline.rom.extract.items import is_tm, tm_moves
from pipeline.rom.extract.script import (
    Cmd, FLOW_STOP, ROM_SIZE_TAG, cmds_for, tb_trainers, untag, decode_at, find_std_scripts, load_cmds, walk,  # noqa: F401
)
from pipeline.rom.tables import _addr
from pipeline.world.rom_image import ROM_BASE, RomError, RomImage

# MapEvents
EV_COUNTS_OFF, EV_OBJ_PTR, EV_COORD_PTR, EV_BG_PTR = 0, 4, 12, 16
OBJ_SIZE, COORD_SIZE, BG_SIZE = 24, 16, 12
# ObjectEventTemplate: localId u8 @0, x s16 @4, y s16 @6, script ptr @16, flag u16 @20
OBJ_LOCAL, OBJ_X, OBJ_Y, OBJ_SCRIPT, OBJ_FLAG = 0, 4, 6, 16, 20
# CoordEvent: x s16 @0, y s16 @2, script ptr @12
CO_X, CO_Y, CO_SCRIPT = 0, 2, 12
# BgEvent: x @0, y @2, kind u8 @5, script ptr @8 or hidden item {u16 item @8, u16 id @10}
BG_X, BG_Y, BG_KIND, BG_UNION = 0, 2, 5, 8
BG_SCRIPT_KINDS = {0, 1, 2, 3, 4}
BG_HIDDEN_ITEM = 7
BG_SECRET_BASE = 8
FLAG_HIDDEN_ITEMS_START = 0x1F4                 # PRIOR: 1.9.3 include/constants/flags.h; a hack may move it (hidden_flags_start)
BADGE01_AFTER_SYSTEM = 0x7                      # FLAG_BADGE01_GET = SYSTEM_FLAGS + 0x7 (1.9.3 flags.h): only without badge_flags
EGG_HATCH_LEVEL = 5                              # pret include/constants/daycare.h:17: an Egg hatches at level 5
STARTER_LEVEL = 5                               # PRIOR: CB2_GiveStarter's ScriptGiveMon(species, 5, ...); live: Mudkip Lv5
# map-script types (1.9.3 constants/map_scripts.h); 2 and 4 are (var u16, value u16, script ptr) tables
MS_TABLE_TYPES = {2, 4}
MS_MAX = 16
TABLE_MAX = 64
STD_OBTAIN_ITEM, STD_FIND_ITEM = 0, 1
VAR_ITEM, VAR_AMOUNT = 0x8000, 0x8001
LOOKBACK_CMDS = 12                               # commands before a use searched for var setters
MAX_CHOICES = 40                                 # `random n` ranges up to this are expanded
VAR_RESULT = 0x800D
VAR_MON_SPECIES, VAR_MON_LEVEL, VAR_MON_ITEM = 0x8004, 0x8005, 0x8006
SUSPECT_LOOKAHEAD = 4                          # commands after a native that must decode
CODE_DISPATCH_MIN_BRANCHES = 8                   # compare-on-result branches of a code-entry dispatcher
FLAG_LOOKAHEAD = 12                              # commands after a giveitem searched for setflag
MART_MAX = 128
MART_LEVELS = 9                                  # a badge-scaled mart's stock lists: 0..8 badges held
CREATEMON_RE = re.compile(rb"\x23(....)\x00\x06", re.S)


def _layout_mechanics(profile) -> dict:
    """1.15.2 on: the engine data's mechanics with the ROM's patch (flag bases, badge flags); {} otherwise."""
    from pipeline.rom.layout import load_layout
    from pipeline.rom.tables import from_layout
    return load_layout(profile).mechanics if from_layout(profile) else {}


def flag_bases(profile) -> dict:
    """mechanics.flag_bases (trainer_flags_start, system_flags = FLAG_SYS_POKEMON_GET); else, 1.15.2 on, the engine
    data's (with the ROM's patch); else the base reference's (an engine seed, not read from any ROM): step_scripts'
    report says which."""
    from pipeline.rom.profile import load_reference
    lm = _layout_mechanics(profile)
    return (getattr(profile, "mechanics", None) or {}).get("flag_bases") \
        or ({k: lm[k] for k in ("trainer_flags_start", "system_flags")} if "system_flags" in lm else None) \
        or load_reference("BPEE_vanilla").mechanics["flag_bases"]


def _flag_get(rom, tables, badges: list[int]) -> int | None:
    """FlagGet: what the field moves' unlock checks call with a badge flag; None when they do not agree on one."""
    from pipeline.rom.extract.items import _r0_calls
    from pipeline.rom.field_moves import field_move_table
    gets = {t for fn, _ in field_move_table(rom, tables)[1] for r0, t in _r0_calls(rom, fn) if r0 in badges}
    return gets.pop() if len(gets) == 1 else None


def hidden_flags_start(rom, get: int) -> tuple[int, list[int]] | None:
    """(FLAG_HIDDEN_ITEMS_START, code addresses) of a 1.15 ROM: what its code adds to a hidden item's id (the 13-bit field
    at bit 11 of the bg event's word: lsls #8, lsrs #19) before it calls FlagGet ``get``. None when no code does, or the
    places disagree."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    half = lambda o: struct.unpack_from("<H", data, o)[0]       # noqa: E731
    found: dict[int, list[int]] = {}
    for m in re.finditer(rb"[\xC0-\xFF]\x0C", data):             # lsrs rD, rS, #19
        o = m.start()
        if o % 2 or o < 8 or o + 44 > len(data) \
                or not any(half(o - 2 * k) & 0xFFC7 == 0x0200 | half(o) >> 3 & 7 for k in range(1, 5)):
            continue
        # register -> (1 when it holds the id, constant added to it)
        regs: dict[int, tuple[int, int]] = {half(o) & 7: (1, 0)}
        for p in range(o + 2, o + 40, 2):
            h = half(p)
            rd, rs, imm, r8 = h & 7, h >> 3 & 7, h >> 6 & 31, h >> 8 & 7
            if h >> 11 == 0b11110:                              # bl
                off = (h & 0x7FF) << 12 | (half(p + 2) & 0x7FF) << 1
                if ROM_BASE + p + 4 + off - (0x800000 if off & 0x400000 else 0) == get and regs.get(0, (0,))[0] == 1:
                    found.setdefault(regs[0][1], []).append(ROM_BASE + o)
                break
            if h >> 11 == 4:                                    # movs rD, #imm
                regs[r8] = (0, h & 0xFF)
            elif h >> 11 == 6:                                  # adds rD, #imm
                if r8 in regs:
                    regs[r8] = (regs[r8][0], regs[r8][1] + (h & 0xFF))
            elif h >> 11 == 9:                                  # ldr rD, [pc, #]
                at = (p + 4 & ~3) + 4 * (h & 0xFF)
                regs[r8] = (0, struct.unpack_from("<I", data, at)[0]) if at + 4 <= len(data) else (0, 0)
            elif h >> 11 in (0, 1):                             # lsls / lsrs: a constant's shift, or the u16 cast's
                was = regs.pop(rs, None) if rd == rs else regs.get(rs)
                regs.pop(rd, None)
                if was and (was[0] == 0 and h >> 11 == 0):
                    regs[rd] = (0, was[1] << imm)
                elif was and imm == 16:
                    regs[rd] = was
            elif h >> 9 == 0b0001100 or h >> 8 == 0x44:         # adds rD, rS, rN / add rD, rS (high registers)
                lo = h >> 9 == 0b0001100
                rd, one, two = (rd, rs, imm & 7) if lo else (rd | h >> 4 & 8, rd | h >> 4 & 8, h >> 3 & 15)
                x, y = regs.get(one), regs.get(two)
                regs.pop(rd, None)
                if x and y and x[0] + y[0] == 1:
                    regs[rd] = (1, x[1] + y[1])
            elif h >> 8 == 0x46:                                # mov rD, rS (high registers)
                was = regs.get(h >> 3 & 15)
                regs.pop(rd | h >> 4 & 8, None)
                if was:
                    regs[rd | h >> 4 & 8] = was
            elif h >> 13 == 3 and h >> 11 & 1 or h >> 11 == 17:  # ldr / ldrb / ldrh rD, [..]
                regs.pop(rd, None)
    return next(iter(found.items())) if len(found) == 1 else None


def prove_trainer_flags(rom, tables, base: int, badges: list[int]) -> str | None:
    """Evidence that this ROM's code adds `base` to a trainer id before FlagGet (battle_setup.c HasTrainerBeenFought:
    movs rK, #m; lsls rK, rK, #n; mov ip, rK; add r0, ip; the u16 cast; bl FlagGet), or None."""
    get, sites = _flag_get(rom, tables, badges), []
    if get is None:
        return None
    data = rom.bytes_at(ROM_BASE, len(rom))
    for m in re.finditer(rb"\x60\x44\x00\x04\x00\x0c", data):       # add r0, ip; lsls r0, #16; lsrs r0, #16
        o = m.start()
        if o % 2 or o < 6 or o + 10 > len(data):
            continue
        mov, shift, ip, hi, lo = struct.unpack_from("<HHH6xHH", data, o - 6)
        k = mov >> 8 & 7
        off = (hi & 0x7FF) << 12 | (lo & 0x7FF) << 1
        if (mov >> 11 == 4 and shift & 0xF83F == k << 3 | k and ip == 0x4684 | k << 3
                and (mov & 0xFF) << (shift >> 6 & 31) == base and hi >> 11 == 0b11110 and lo >> 11 == 0b11111
                and ROM_BASE + o + 10 + off - (0x800000 if off & 0x400000 else 0) == get):
            sites.append(ROM_BASE + o - 6)
    return (f"trainer_flags_start {base:#x}: the ROM's code adds it to a trainer id before FlagGet ({get:#010x}) at "
            + ", ".join(f"{a:#010x}" for a in sites)) if sites else None


def badge_flags(profile) -> list[int]:
    """The badge flags in badge order: mechanics.badge_flags; else, 1.15.2 on, FLAG_BADGE01_GET .. + NUM_BADGES - 1
    from the engine data (with the ROM's patch); else SYSTEM_FLAGS + 0x7 .. + 0xE."""
    bf = (getattr(profile, "mechanics", None) or {}).get("badge_flags")
    if bf:
        return list(bf)
    lm = _layout_mechanics(profile)
    if "badge01_flag" in lm:
        return [lm["badge01_flag"] + i for i in range(lm["num_badges"])]
    return [flag_bases(profile)["system_flags"] + BADGE01_AFTER_SYSTEM + i for i in range(8)]


def find_createmon_native(rom: RomImage) -> dict | None:
    """ScrCmd_createmon: the pointer shared by the `callnative X; <side=0, slot=6>` sequences of
    givemon (the most common callnative target followed by the 00 06 inline header)."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    cnt: Counter = Counter(untag(struct.unpack("<I", m.group(1))[0]) for m in CREATEMON_RE.finditer(data))
    if not cnt:
        return None
    (addr, n), *rest = cnt.most_common(2)
    if n < 5 or (rest and rest[0][1] * 2 > n):
        return None
    return {"addr": addr, "count": n,
            "evidence": [f"callnative {addr:#010x} followed by inline side=0 slot=6 in {n} places "
                         f"(next most common: {rest[0][1] if rest else 0})"]}


SPEAKER_CALL_RE = re.compile(rb"\x23(....)...[\x08\x09]\xdf...[\x08\x09]\x66", re.S)


def find_speakername_native(rom: RomImage) -> dict | None:
    """1.15.2 ScrCmd_setspeakername, by a scripted phone call: `callnative X; .4byte name; pokenavcall text;
    waitmessage`. X's operand read as commands gives battles and jumps the script does not have."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    cnt = Counter(p for m in SPEAKER_CALL_RE.finditer(data)
                  if (p := untag(struct.unpack("<I", m.group(1))[0])) & 1 and rom.contains(p - 1))
    if len(cnt) != 1 or (n := cnt.total()) < 2:
        return None
    addr = next(iter(cnt))
    return {"addr": addr, "count": n,
            "evidence": [f"callnative {addr:#010x}, a pointer, then pokenavcall and waitmessage in {n} places"]}


STAT_BOOST_RE = re.compile(rb"\x23(...[\x08-\x0b])[\x00-\x03]\x00(?!\x00{14})(?:[\x00-\x06]\x00){7}", re.S)
# any call of it: a battler or stage may also be a variable (VarGet) or negative
ANY_BOOST_RE = re.compile(rb"\x23(...[\x08-\x0b])(?:[\x00-\x03]\x00|.[\x40-\xff])(?!\x00{14})(?:[\x00-\x06]\x00|.[\x40-\xff]){7}",
                          re.S)
# species, level, item and four moves of a wild Pokemon, then the same of a second one: none
WILD_MOVES_RE = re.compile(rb"\x23(...[\x08-\x0b])(?!\x00\x00)..[\x01-\x64].[\x00-\x03](?!\x00\x00)(?:.[\x00-\x03]){4}\x00{13}", re.S)
MIN_INLINE_CALLS = 5


def _inline_native(rom: RomImage, shape: re.Pattern, what: str, every: re.Pattern | None = None) -> dict | None:
    """The one native with MIN_INLINE_CALLS `callnative`s followed by data of this shape and every one by `every`'s
    (default the same); None when none or several are."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    count = lambda rx: Counter(p for m in rx.finditer(data)                   # noqa: E731
                               if (p := untag(struct.unpack("<I", m[1])[0])) & 1 and rom.contains(p - 1))
    cnt = count(shape)
    loose = count(every) if every else cnt
    found = [(a, loose[a]) for a, n in cnt.items() if n >= MIN_INLINE_CALLS and loose[a] == sum(
        data.count(b"\x23" + struct.pack("<I", w)) for w in (a, a + ROM_SIZE_TAG))]
    if len(found) != 1:
        return None
    addr, n = found[0]
    return {"addr": addr, "count": n, "evidence": [f"callnative {addr:#010x} followed by {what} in all {n} places"]}


def find_stat_boost_native(rom: RomImage) -> dict | None:
    """ScrCmd_settotemboost (asm/macros/event.inc)."""
    return _inline_native(rom, STAT_BOOST_RE, "a battler 0-3 and seven stat stages 0-6", ANY_BOOST_RE)


def find_wild_moves_native(rom: RomImage) -> dict | None:
    """A hack's own setwildbattle that names the wild Pokemon's moves too: its operand read as commands is not script."""
    return _inline_native(rom, WILD_MOVES_RE, "a species, level, item and four moves, and an empty second Pokemon")


OBJ_ITEM_NATIVE_RE = re.compile(rb"\x23(....)\x1a\x00\x80\x0d\x80\x1a\x01\x80\x09\x80\x09\x01", re.S)
OBJ_ITEM_OFF, OBJ_QTY_OFF = 14, 10     # trainerRange_berryTreeId holds the item; low nibble of +10 the quantity
THUMB_LDRH_R2_R3_0E, THUMB_LDRB_R3_R3_0A = 0x89DA, 0x7A9B
THUMB_MOVS_R1 = 0x2100                 # movs r1,#imm8 ; followed by lsls r1,r1,#2 (0x0089)
THUMB_LSLS_R1_2 = 0x0089


def find_object_item_native(rom: RomImage) -> dict | None:
    """The native of Seaglass's shared item-ball script: `callnative N; setorcopyvar 0x8000,
    VAR_RESULT; setorcopyvar 0x8001, 0x8009; callstd STD_FIND_ITEM`. N reads the calling object's
    template: item = u16 @0xE, quantity = low nibble of u8 @0xA (0 -> 1). Verified by the two Thumb
    loads (`ldrh r2,[r3,#0xe]`, `ldrb r3,[r3,#0xa]`) inside N."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    for m in OBJ_ITEM_NATIVE_RE.finditer(data):
        ptr = struct.unpack("<I", m.group(1))[0]
        if not rom.contains(ptr - 1, 0x40):
            continue
        code = struct.unpack("<32H", rom.bytes_at(ptr - 1, 64))
        if THUMB_LDRH_R2_R3_0E in code and THUMB_LDRB_R3_R3_0A in code:
            bound = next((((code[i] & 0xFF) << 2) for i in range(len(code))
                          if code[i] & 0xFF00 == THUMB_MOVS_R1 and THUMB_LSLS_R1_2 in code[i + 1:]), None)
            return {"addr": ptr, "item_bound": bound, "evidence": [
                f"the native bounds the item id at {bound} (`item >= bound -> 1`)",
                f"script at {ROM_BASE + m.start():#010x}: callnative {ptr:#010x} then setorcopyvar "
                "0x8000<-VAR_RESULT, 0x8001<-0x8009, callstd STD_FIND_ITEM; the native loads "
                "u16 @0xE and u8 @0xA of the object template (item, quantity nibble)"]}
    return None


STATIC_MON_RE = re.compile(rb"\x16\x04\x80(..)\x16\x05\x80(..)\x16\x06\x80(..)\x25(..)", re.S)


def find_static_mon_special(rom: RomImage) -> dict | None:
    """The `special` that sets up a scripted wild battle from VAR_0x8004 species, 0x8005 level,
    0x8006 item. Found by shape: `setvar 0x8004,A; setvar 0x8005,B; setvar 0x8006,C; special S`
    where, for one S, there are >= 5 uses with >= 5 distinct species, almost all with a level of
    1..100 (other specials that take those vars use one or two species or small counters).
    `addr` holds the special id."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    uses: dict[int, list[tuple[int, int]]] = {}
    for m in STATIC_MON_RE.finditer(data):
        sp, lv, _it, spec = (struct.unpack("<H", g)[0] for g in m.groups())
        uses.setdefault(spec, []).append((sp, lv))
    best = None
    for spec, us in uses.items():
        ok = [u for u in us if 0 < u[0] < 2048 and 1 <= u[1] <= 100]
        if len(us) >= 5 and len(ok) >= 0.9 * len(us) and len({u[0] for u in ok}) >= 5:
            if best is None or len(us) > len(uses[best]):
                best = spec
    if best is None:
        return None
    n = len(uses[best])
    return {"addr": best, "evidence": [
        f"special {best:#x} follows `setvar 0x8004 species; setvar 0x8005 level; setvar 0x8006 item` "
        f"in {n} places with {len({u[0] for u in uses[best]})} distinct species"]}


# sPokeballCoords {60,64},{120,88},{180,64}, sStarterLabelCoords {0,9},{16,10},{8,4}, then u16 sStarterMon[3]
# (1.9.3 src/starter_choose.c, declared in this order; alignment padding between them)
STARTER_RE = re.compile(rb"\x3c\x40\x78\x58\xb4\x40(?:\x00\x00)?\x00\x09\x10\x0a\x08\x04(?:\x00\x00)?(......)", re.S)
BALL_COORDS, LABEL_COORDS = b"\x3c\x40\x78\x58\xb4\x40", b"\x00\x09\x10\x0a\x08\x04"
STARTER_NEAR = 0x40      # a newer compiler places starter_choose.c's small tables in another order, within this


def find_starter_mon(rom: RomImage) -> dict | None:
    """sStarterMon, the Birch-bag starter species, found by the two coordinate tables declared before it; else (a
    newer compiler's order, 1.15.2) the one run of three u16 species within STARTER_NEAR bytes of both tables that
    code references (a literal-pool word holds its address)."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    for m in STARTER_RE.finditer(data):
        sps = list(struct.unpack("<3H", m.group(1)))
        if all(0 < sp < 2048 for sp in sps):
            return {"addr": ROM_BASE + m.start(1), "species": sps, "evidence": [
                f"three u16 species after the ball / label coordinate tables of starter_choose.c at "
                f"{ROM_BASE + m.start():#010x}"]}
    ball, label = data.find(BALL_COORDS), data.find(LABEL_COORDS)
    if ball < 0 or label < 0 or abs(ball - label) > STARTER_NEAR:
        return None
    lo = min(ball, label) - STARTER_NEAR & ~1
    hits = []
    for o in range(lo, max(ball, label) + STARTER_NEAR, 2):
        sps = list(struct.unpack("<3H", data[o:o + 6]))
        a = ROM_BASE + o
        if all(0 < sp < 2048 for sp in sps) and any(i % 4 == 0 for i in _all(data, struct.pack("<I", a))):
            hits.append((a, sps))
    if len(hits) != 1:
        return None
    (a, sps), = hits
    return {"addr": a, "species": sps, "evidence": [
        f"three u16 species at {a:#010x}, the only run of them within {STARTER_NEAR:#x} bytes of starter_choose.c's "
        f"ball ({ROM_BASE + ball:#010x}) and label ({ROM_BASE + label:#010x}) coordinate tables that a literal-pool "
        "word references"]}


def _all(data: bytes, pat: bytes):
    i = data.find(pat)
    while i >= 0:
        yield i
        i = data.find(pat, i + 1)


def find_badge_marts(rom: RomImage, priced: set[int]) -> list[tuple[int, list[list[int]]]]:
    """[(table, its stock lists)] for `pokemart` with a NULL list, which some hacks fill in code by the number of badges:
    MART_LEVELS pointers in a row to 0-terminated lists of distinct `priced` items, each holding all of the list before
    it, the last more than the first. A longer row is a table with other pointers beside it: the table starts at the one
    address in the row that the ROM points to; when that does not settle it nothing at all is claimed ([]), as the game
    may use that table."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    words = struct.unpack(f"<{len(data) // 4}I", data[:len(data) // 4 * 4])
    end = ROM_BASE + len(data) - 2 * MART_MAX

    def stock(p: int) -> list[int] | None:
        if p % 2 or not ROM_BASE <= p < end:
            return None
        ids: list[int] = []
        for (v,) in struct.iter_unpack("<H", data[p - ROM_BASE:p - ROM_BASE + 2 * MART_MAX]):
            if v == 0:
                return ids if len(ids) > 1 else None
            if v not in priced or v in ids:
                return None
            ids.append(v)
        return None

    out, run = [], []
    for i, w in enumerate((*words, 0)):
        ids = stock(w)
        if ids is not None and run and set(run[-1]) <= set(ids):
            run.append(ids)
            continue
        if len(run) >= MART_LEVELS and len(run[-1]) > len(run[0]):
            at = ROM_BASE + 4 * (i - len(run))
            starts = range(len(run) - MART_LEVELS + 1)
            if len(starts) > 1:
                starts = [k for k in starts if at + 4 * k in words]
            if len(starts) != 1:
                return []
            k = starts[0]
            out.append((at + 4 * k, run[k:k + MART_LEVELS]))
        run = [] if ids is None else [ids]
    return out


def find_std(rom: RomImage, profile=None) -> dict | None:
    """profile None (the expansion finder call has none) keeps find_std_scripts' expansion table."""
    from pipeline.rom.extract.script import STD_1_15
    from pipeline.rom.tables import from_layout
    t = find_std_scripts(rom, cmds_for(profile) if profile is not None else None,
                         *([STD_1_15] if profile is not None and from_layout(profile) else []))
    return None if t is None else dict(t, addr=int(t["addr"], 0))


def _s16(v: int) -> int:
    return v - 0x10000 if v & 0x8000 else v


class Scanner:
    def __init__(self, ctx):
        self.ctx = ctx
        self.rom = ctx.rom
        self.cmds = cmds_for(ctx.profile)
        rt = ctx.profile.rom_tables
        std = rt.get("std_scripts")
        self.std = _addr(std["addr"]) if std else None
        cm = rt.get("createmon_native")
        cm_addr = _addr(cm["addr"]) if cm else None
        self.createmon = cm_addr
        on = rt.get("object_item_native")
        self.obj_item_native = _addr(on["addr"]) if on else None
        self.item_bound = on.get("item_bound") if on else None
        sb = rt.get("stat_boost_native")
        self.stat_boost = _addr(sb["addr"]) if sb else None
        self.boost_calls: set[int] = set()          # its calls the map scan reached
        wm = rt.get("wild_moves_native")
        self.wild_moves = _addr(wm["addr"]) if wm else None
        self.start_boosts: dict[int, list] = {}     # trainer -> the start_boosts of each battle command reached
        self._boosts: dict = {"else": []}           # _start_boosts of the script being scanned
        ss = rt.get("static_mon_special")
        self.static_special = _addr(ss["addr"]) if ss else None
        self.starter = find_starter_mon(self.rom)
        self.vanilla = getattr(ctx.profile, "layout", None) == "vanilla"
        self.static_addrs: set[int] = set()         # setwildbattle commands the map scan reached
        self.badge_of = {f: i + 1 for i, f in enumerate(badge_flags(ctx.profile))}
        self._badge_marts: list | None = None       # find_badge_marts, looked for at the first NULL pokemart
        self.pokemon_get = flag_bases(ctx.profile)["system_flags"]   # FLAG_SYS_POKEMON_GET: set before ChooseStarter
        self.trainers = {t["id"]: t for t in ctx.data.get("trainers", [])}
        self.tm = tm_moves(ctx.rom, ctx.tables) if "items" in rt else {}
        self.hidden_start, self.hidden_code = FLAG_HIDDEN_ITEMS_START, []
        from pipeline.rom.tables import from_layout
        if from_layout(ctx.profile) and (get := _flag_get(self.rom, ctx.tables, list(self.badge_of))) is not None:
            self.hidden_start, self.hidden_code = hidden_flags_start(self.rom, get) or (self.hidden_start, [])
        self.events: list[dict] = []
        self.trainer_maps: dict[int, list[str]] = {}
        self.unknown_ops: dict[int, list] = {}      # op -> [addrs set, example (map, addr)]
        self.native_calls: dict[int, list] = {}
        self._call_targets: set[int] = set()
        self._jumpers: dict[int, list[Cmd]] = {}
        self._budget = 0
        self._in_dispatcher = False
        self.forbidden_unresolved: Counter = Counter()
        self._why = ""
        self.suspect: dict[int, list] = {}          # native -> [places set, example (map, addr)]
        self.bad_ptrs: list[tuple[str, int, str]] = []
        self.errors: list[tuple[str, str]] = []
        self.unresolved: list[tuple[str, int, str]] = []
        self.counts: Counter = Counter()
        self.seen_keys: set = set()

    # -- naming -------------------------------------------------------------------------
    def _name(self, kind: str, id_: int) -> str | None:
        try:
            return getattr(self.ctx.tables, kind)(id_).name.strip() or None
        except Exception:
            return None

    def _item(self, item: int, qty: int | None = None) -> dict:
        d = {"item": item, "item_name": self._name("item", item)}
        if qty is not None:
            d["quantity"] = qty
        try:
            if is_tm(self.rom, self.ctx.tables, item) and item in self.tm:
                d["tm_move"] = self.tm[item]
                d["tm_move_name"] = self._name("move", self.tm[item])
        except Exception:
            pass
        return d

    # -- event plumbing -----------------------------------------------------------------
    def _emit(self, m, origin: dict, kind: str, key, **fields) -> None:
        # One event per script command per map; item balls share a script, so they key on the object.
        full = (m.group, m.num, origin["id"] if kind in ("item_ball", "hidden_item") else None, kind, key)
        if full in self.seen_keys:
            return
        self.seen_keys.add(full)
        ev = {"type": kind, "map": f"{m.group}.{m.num}", "map_name": m.mapsec_name}
        for k in ("x", "y", "object_id"):
            if k in origin:
                ev[k] = origin[k]
        ev["source"] = origin["source"]
        ev["script"] = f"0x{origin['script']:08X}"
        if kind == "static_mon" and (boosts := self._boosts.get(key[0], self._boosts["else"])) != []:
            ev["start_boosts"] = boosts
        ev.update(fields)
        self.events.append(ev)

    def _bad(self, m, what: str, ptr: int) -> None:
        self.bad_ptrs.append((f"{m.group}.{m.num}", ptr, what))

    # -- scripts ------------------------------------------------------------------------
    def _walk(self, m, entry: int):
        res = walk(self.rom, entry, self.cmds, self.std)
        mapid = f"{m.group}.{m.num}"
        for addr, op in res.unknown:
            self.unknown_ops.setdefault(op, [set(), (mapid, addr)])[0].add(addr)
        for c in res.natives:
            if c.name in ("callnative", "gotonative") \
                    and c.args[0] not in (self.createmon, self.obj_item_native, self.stat_boost, self.wild_moves):
                self.native_calls.setdefault(c.args[0], [set(), (mapid, c.addr)])[0].add(c.addr)
        return res

    def _blocked(self, mapid: str, res, by_addr: dict[int, Cmd]) -> set[int]:
        """Commands after a native (other than the known createmon / item-ball ones) whose
        following bytes stop decoding within a few commands: the native probably consumes
        inline data, so what the walker read after it is not trustworthy. The path is stopped
        there: the straight-line commands after the native are excluded."""
        blocked: set[int] = set()
        for c in res.natives:
            if c.name not in ("callnative", "gotonative") \
                    or c.args[0] in (self.createmon, self.obj_item_native, self.stat_boost, self.wild_moves):
                continue
            pc, bad = c.addr + c.length, False
            for _ in range(SUSPECT_LOOKAHEAD):
                d = decode_at(self.rom, pc, self.cmds)
                if d is None:
                    bad = True
                    break
                if d.name in FLOW_STOP or d.name == "goto":
                    break
                pc += d.length
            if not bad:
                continue
            ent = self.suspect.setdefault(c.args[0], [set(), (mapid, c.addr)])
            ent[0].add(c.addr)
            pc = c.addr + c.length
            while pc in by_addr:
                d = by_addr[pc]
                blocked.add(pc)
                if d.name in FLOW_STOP or d.name == "goto":
                    break
                pc += d.length
        return blocked

    def _battle_start(self, by_addr: dict[int, Cmd], cmd: Cmd) -> tuple[int | None, bool]:
        """(the battle the straight line after `cmd` starts: its trainerbattle or dowildbattle, else the first waitstate
        (a special started it); None when the line ends first, calls a subroutine or another path joins it on the way;
        whether the script may branch off on the way)."""
        pc, wait, forks = cmd.addr + cmd.length, None, False
        while (c := by_addr.get(pc)) is not None and pc not in self._jumpers and pc not in self._call_targets:
            if c.name in ("trainerbattle", "dowildbattle"):
                return pc, forks
            if c.name in FLOW_STOP or c.name in ("goto", "gotostd", "call", "call_if"):
                break
            forks = forks or c.name == "goto_if" and wait is None
            wait = wait or (pc if c.name == "waitstate" else None)
            pc += c.length
        return wait, forks

    def _start_boosts(self, mapid: str, res, by_addr: dict[int, Cmd]) -> dict:
        """{address of the command that starts a battle: the stat stages the script queued for it, [{battler (1 the first
        foe, 3 the second), boosts: {stat: stages}}], or None (a stage read from a variable)}; "else": every other battle
        of the script, [] or None when a boost could not be tied to its battle or may reach another one by a branch."""
        out: dict = {"else": []}
        for c in res.natives:
            if c.name != "callnative" or c.args[0] != self.stat_boost:
                continue
            self.boost_calls.add(c.addr)
            who, *stages = struct.unpack("<8H", self.rom.bytes_at(c.addr + 5, 16))
            at, forks = self._battle_start(by_addr, c)
            if at is None or forks:
                out["else"] = None
            if at is None:
                self._unres(mapid, c.addr, "starting stat boost: no battle found for it")
            elif max(who, *stages) >= 0x4000 or out.get(at, []) is None:
                out[at] = None
            else:
                out.setdefault(at, []).append({"battler": who, "boosts": {k: v for k, v in zip(BOOST_KEYS, stages) if v}})
        if len(out) > 1:        # a scripted wild battle: from the command that sets its Pokemon up, too
            for c in res.cmds:
                if c.name in ("setwildbattle", "special", "callnative"):
                    at, _ = self._battle_start(by_addr, c)
                    out[c.addr] = None if at is None else out.get(at, out["else"])
        return out

    def _after_flag(self, by_addr: dict[int, Cmd], cmd: Cmd) -> int | None:
        """First setflag on the straight-line path after `cmd` (through conditional branches)."""
        pc = cmd.addr + cmd.length
        for _ in range(FLAG_LOOKAHEAD):
            c = by_addr.get(pc)
            if c is None or c.name in ("end", "return", "goto", "gotostd", "releaseall"):
                return None
            if c.name == "setflag":
                return c.args[0]
            pc += c.length
        return None

    def _prev(self, by_addr: dict[int, Cmd]) -> dict[int, Cmd]:
        return {c.addr + c.length: c for c in by_addr.values()}

    def _resolve(self, prev: dict[int, Cmd], at: int, v: int) -> list[int] | None:
        """Values `v` can hold just before the command at `at`, as a sorted list: a literal; or,
        for a variable, what the decoded commands leading to `at` put there (setvar / setorcopyvar
        / copyvar, `addvar` offsets, `random n` on VAR_RESULT = n outcomes), following fall-through
        and every goto/goto_if into a join point, at most LOOKBACK_CMDS commands back. None (and
        `self._why`) when a path cannot be told: a specialvar/call result, a subroutine entry,
        too many outcomes, or no setter within reach. Decoded commands only, never the ROM bytes."""
        if v < 0x4000:
            return [v]
        self._budget = 400
        r = self._before(prev, at, v, LOOKBACK_CMDS, {})
        return None if r is None else sorted(r)

    def _before(self, prev, at: int, v: int, depth: int, memo: dict) -> set[int] | None:
        key = (at, v)
        if key in memo:
            return memo[key]
        self._budget -= 1
        if depth <= 0 or self._budget <= 0:
            self._why = "no setter within reach (set on another path)"
            return None
        out: set[int] = set()
        if at in self._call_targets:
            self._why = "subroutine entered by call"
            return None
        preds: list[tuple[Cmd, bool]] = []          # (command, falls into `at`)
        p = prev.get(at)
        if p is not None and p.name not in ("goto", "end", "return", "gotostd", "endram", "returnram"):
            preds.append((p, True))
        preds += [(j, False) for j in self._jumpers.get(at, [])]
        if not preds:
            self._why = "no setter within reach (set on another path)"
            return None
        for p, falls in preds:
            r = self._effect(prev, p, v, depth, memo) if falls else \
                self._before(prev, p.addr, v, depth - 1, memo)
            if r is None:
                memo[key] = None
                return None
            out |= r
            if len(out) > MAX_CHOICES:
                self._why = f"more than {MAX_CHOICES} possible values"
                memo[key] = None
                return None
        memo[key] = out
        return out

    def _effect(self, prev, p: Cmd, v: int, depth: int, memo: dict) -> set[int] | None:
        """Values of `v` after command `p` (which falls through)."""
        n = p.name
        if n in ("setvar", "setorcopyvar", "copyvar") and p.args[0] == v:
            src = p.args[1]
            if n == "setvar" or (n == "setorcopyvar" and src < 0x4000):
                return {src}
            if src == v:
                return self._before(prev, p.addr, v, depth - 1, memo)
            return self._before(prev, p.addr, src, depth - 1, memo)
        if n == "addvar" and p.args[0] == v:
            r = self._before(prev, p.addr, v, depth - 1, memo)
            return None if r is None else {x + p.args[1] for x in r}
        if n == "random" and v == VAR_RESULT:
            if 0 < p.args[0] <= MAX_CHOICES:
                return set(range(p.args[0]))
            self._why = f"random {p.args[0]} has too many outcomes"
            return None
        if n == "specialvar" and p.args[0] == v:
            self._why = f"set by specialvar {p.args[1]:#x}"
            return None
        if v == VAR_RESULT and n in ("callstd", "call", "callnative", "special", "specialvar"):
            self._why = f"VAR_RESULT may be overwritten by {n}"
            return None
        return self._before(prev, p.addr, v, depth - 1, memo)

    def _scan_script(self, m, origin: dict, entry: int) -> None:
        res = self._walk(m, entry)
        by_addr = {c.addr: c for c in res.cmds}
        mapid = f"{m.group}.{m.num}"
        blocked = self._blocked(mapid, res, by_addr)
        prev = self._prev(by_addr)
        self._call_targets = {c.args[-1] for c in res.cmds if c.name in ("call", "call_if")}
        self._jumpers = {}
        for c in res.cmds:
            if c.name in ("goto", "goto_if"):
                self._jumpers.setdefault(c.args[-1], []).append(c)
        self._boosts = self._start_boosts(mapid, res, by_addr)
        self._in_dispatcher = self._is_code_dispatcher(res)
        forb = {"forbidden": "cheat_code"} if self._in_dispatcher else {}
        for c in res.cmds:
            n = c.name
            if c.addr in blocked:
                continue
            if n == "trainerbattle":
                for tid in tb_trainers(c):
                    t = self.trainers.get(tid)
                    if t is None:
                        self._unres(mapid, c.addr, f"trainerbattle id {tid} not in the trainer table")
                        continue
                    lst = self.trainer_maps.setdefault(tid, [])
                    if mapid not in lst:
                        lst.append(mapid)
                    self.start_boosts.setdefault(tid, []).append(self._boosts.get(c.addr, self._boosts["else"]))
                    self._emit(m, origin, "trainer_battle", (c.addr, tid), trainer=tid,
                               trainer_name=t.get("name"))
            elif n == "callstd" and c.args[0] in (STD_OBTAIN_ITEM, STD_FIND_ITEM):
                s0, s1 = by_addr.get(c.addr - 10), by_addr.get(c.addr - 5)
                if not (s0 and s1 and s0.name == s1.name == "setorcopyvar"
                        and s0.args[0] == VAR_ITEM and s1.args[0] == VAR_AMOUNT):
                    continue
                item, qty = s0.args[1], s1.args[1]
                pre = by_addr.get(s0.addr - 5)
                if (origin["source"] == "object" and c.args[0] == STD_FIND_ITEM and pre is not None
                        and pre.name == "callnative" and pre.args[0] == self.obj_item_native
                        and item == 0x800D and qty == 0x8009):
                    item, qty = origin["obj_item"], origin["obj_qty"]
                    if self.item_bound and item >= self.item_bound:
                        item = 1
                    self._emit(m, origin, "item_ball", (c.addr,), flag=origin.get("flag"),
                               **self._item(item, qty or 1))
                    continue
                items = self._resolve(prev, s0.addr, item)
                qtys = self._resolve(prev, s1.addr, qty)
                if items is None or qtys is None or len(items) * len(qtys) > MAX_CHOICES:
                    bad = item if items is None else qty
                    self._unres(mapid, c.addr, f"item/quantity from unresolved var {bad:#06x}: {self._why}")
                    continue
                choice = {"choice": True} if len(items) * len(qtys) > 1 else {}
                for item in items:
                    for qty in qtys:
                        if c.args[0] == STD_FIND_ITEM and origin["source"] == "object":
                            self._emit(m, origin, "item_ball", (c.addr, item, qty),
                                       flag=origin.get("flag"), **self._item(item, qty), **choice)
                        else:
                            f = {}
                            fl = self._after_flag(by_addr, c)
                            if fl is not None:
                                f["flag"] = fl
                            self._emit(m, origin, "gift_item", (c.addr, item, qty),
                                       **self._item(item, qty), **choice, **f, **forb)
            elif n == "pokemart" and c.args[0] == 0:
                self._null_mart(m, origin, entry, c)
            elif n == "pokemart":
                items = self._mart(m, c.args[0])
                if items is not None:
                    self._emit(m, origin, "shop", (c.addr,), items=[self._item(i) for i in items],
                               **self._shop_when(entry, c))
            elif n == "callnative" and c.args[0] == self.createmon:
                self._createmon(m, origin, prev, c, mapid, forb)
            elif n == "callnative" and c.args[0] == self.wild_moves:
                self._wild_moves(m, origin, prev, c, mapid)
            elif n == "givemon":       # pret pokeemerald's own command (species, level, item); expansion uses createmon
                self._givemon(m, origin, prev, c, mapid, forb)
            elif n == "giveegg" and self.vanilla:     # pret ScrCmd_giveegg (src/scrcmd.c): species, VarGet'd
                sps = self._resolve(prev, c.addr, c.args[0])
                if sps is None or len(sps) > MAX_CHOICES:
                    self._unres(mapid, c.addr, f"giveegg species from unresolved var {c.args[0]:#06x}: {self._why}")
                    continue
                for sp in sps:      # an Egg hatches at EGG_HATCH_LEVEL 5 (pret include/constants/daycare.h:17)
                    self._emit(m, origin, "gift_mon", (c.addr, sp), species=sp, species_name=self._name("species", sp),
                               level=EGG_HATCH_LEVEL, egg=True, **({"choice": True} if len(sps) > 1 else {}),
                               **self._hide(origin), **forb)
            elif n == "setwildbattle":
                self.static_addrs.add(c.addr)
                sp, lv, it = c.args[0], c.args[1], c.args[2]
                f = {"item": it, "item_name": self._name("item", it)} if it else {}
                self._emit(m, origin, "static_mon", (c.addr,), species=sp,
                           species_name=self._name("species", sp), level=lv, **f, **self._hide(origin))
            elif n == "special" and self.static_special is not None and c.args[0] == self.static_special:
                self._special_mon(m, origin, prev, c, mapid)
            elif n == "setflag" and c.args[0] == self.pokemon_get and self.starter:
                for sp in self.starter["species"]:     # the bag scene: ChooseStarter gives one of these
                    self._emit(m, origin, "gift_mon", (c.addr, sp), species=sp, species_name=self._name("species", sp),
                               level=STARTER_LEVEL, choice=True, starter=True)
            elif n == "setflag" and c.args[0] in self.badge_of:
                self._emit(m, origin, "badge", (c.args[0],), badge=self.badge_of[c.args[0]],
                           flag=c.args[0])

    def _shop_when(self, entry: int, c: Cmd) -> dict:
        """{"when": paths} (graph._var_when's shape: the shop opens when every check of one path holds) when every path
        of the script to the `pokemart` command `c` checks a flag, variable or item; {} when one path is free or unread."""
        from pipeline.rom.extract.triggers import script_paths
        from pipeline.world.graph import _var_when

        paths, over = script_paths(self.rom, entry, self.cmds, self.std)
        mine = [(w, trail) for w, trail, _ in paths if any(t.addr == c.addr for t in trail)]
        when = None if over or not mine else _var_when(mine)
        return {"when": when} if when and all(when) else {}

    def _null_mart(self, m, origin: dict, entry: int, c: Cmd) -> None:
        """`pokemart NULL`: one shop event per number of badges held (`badges`, whichever they are; the last: that many or
        more), with the items every table found sells then (a game setting may pick the table: not read). `when` is the
        script's own checks only. No table: one event with no items, so the clerk's shop is known to be open there and its
        stock is not claimed."""
        if self._badge_marts is None:
            count = self.ctx.profile.rom_tables["items"]["count"]
            self._badge_marts = find_badge_marts(self.rom, {i for i in range(1, count) if self.ctx.tables.item(i).price})
        when = self._shop_when(entry, c)
        if not self._badge_marts:
            self._bad(m, "pokemart NULL (stock chosen in code, no badge-count table found): list", 0)
            self._emit(m, origin, "shop", (c.addr,), items=[], **when)
            return
        for n, first in enumerate(self._badge_marts[0][1]):
            ids = [i for i in first if all(i in lists[n] for _, lists in self._badge_marts)]
            self._emit(m, origin, "shop", (c.addr, n), items=[self._item(i) for i in ids], badges=n, **when)

    def _mart(self, m, ptr: int) -> list[int] | None:
        if not self.rom.contains(ptr, 2):
            self._bad(m, "pokemart item list", ptr)
            return None
        items = []
        try:
            for i in range(MART_MAX):
                v = self.rom.u16(ptr + 2 * i)
                if v == 0:
                    return items
                items.append(v)
        except RomError:
            pass
        self._bad(m, "pokemart list without terminator", ptr)
        return None

    def _unres(self, mapid: str, addr: int, reason: str) -> None:
        if self._in_dispatcher:      # forbidden machinery: one aggregated line per map
            self.forbidden_unresolved[mapid] += 1
            return
        self.unresolved.append((mapid, addr, reason))

    @staticmethod
    def _hide(origin: dict) -> dict:
        """The object's hide flag: its gift or static Pokemon is there only while the flag is clear."""
        return {"flag": origin["flag"]} if origin["source"] == "object" and origin.get("flag") else {}

    def _createmon(self, m, origin, prev, c: Cmd, mapid: str, forb: dict) -> None:
        d = c.addr + 5
        side = self.rom.u8(d)
        raw_sp, raw_lv, flags = self.rom.u16(d + 2), self.rom.u16(d + 4), self.rom.u32(d + 6)
        sps, lvs = self._resolve(prev, c.addr, raw_sp), self._resolve(prev, c.addr, raw_lv)
        if sps is None or lvs is None or len(sps) * len(lvs) > MAX_CHOICES:
            bad = raw_sp if sps is None else raw_lv
            self._unres(mapid, c.addr, f"createmon species/level from unresolved var {bad:#06x}: {self._why}")
            return
        f = {}
        if flags & 1:
            item = self.rom.u16(d + 10)
            f = {"item": item, "item_name": self._name("item", item)}
        f |= self._hide(origin)
        kind = "gift_mon" if side == 0 else "static_mon"
        choice = {"choice": True} if len(sps) * len(lvs) > 1 else {}
        for sp in sps:
            for lv in lvs:
                self._emit(m, origin, kind, (c.addr, sp, lv), species=sp,
                           species_name=self._name("species", sp), level=lv, **f, **choice,
                           **(forb if kind == "gift_mon" else {}))

    def _givemon(self, m, origin, prev, c: Cmd, mapid: str, forb: dict) -> None:
        sps, lvs = self._resolve(prev, c.addr, c.args[0]), self._resolve(prev, c.addr, c.args[1])
        if sps is None or lvs is None or len(sps) * len(lvs) > MAX_CHOICES:
            bad = c.args[0] if sps is None else c.args[1]
            self._unres(mapid, c.addr, f"givemon species/level from unresolved var {bad:#06x}: {self._why}")
            return
        item = c.args[2]
        f = ({"item": item, "item_name": self._name("item", item)} if item else {}) | self._hide(origin)
        choice = {"choice": True} if len(sps) * len(lvs) > 1 else {}
        for sp in sps:
            for lv in lvs:
                self._emit(m, origin, "gift_mon", (c.addr, sp, lv), species=sp, species_name=self._name("species", sp),
                           level=lv, **f, **choice, **forb)

    def _wild_moves(self, m, origin, prev, c: Cmd, mapid: str) -> None:
        raw_sp, lv, raw_it = struct.unpack("<HBH", self.rom.bytes_at(c.addr + 5, 5))
        sps, its = self._resolve(prev, c.addr, raw_sp), self._resolve(prev, c.addr, raw_it)
        if sps is None or its is None or len(sps) * len(its) > MAX_CHOICES:
            self._unres(mapid, c.addr, f"wild battle with moves: species/item unresolved: {self._why}")
            return
        for sp in sps:
            for it in its:
                f = {"item": it, "item_name": self._name("item", it)} if it else {}
                self._emit(m, origin, "static_mon", (c.addr, sp, it), species=sp, species_name=self._name("species", sp),
                           level=lv, **f, **({"choice": True} if len(sps) * len(its) > 1 else {}), **self._hide(origin))

    def _special_mon(self, m, origin, prev, c: Cmd, mapid: str) -> None:
        """`setvar 0x8004 species; setvar 0x8005 level; setvar 0x8006 item; special <static>`:
        the legendary / event encounters (the special sets up the wild mon, a later special starts
        the battle)."""
        vals = [self._resolve(prev, c.addr, v) for v in (VAR_MON_SPECIES, VAR_MON_LEVEL, VAR_MON_ITEM)]
        # the three setvars sit right before the special; resolving each through the others is fine
        if any(v is None for v in vals) or len(vals[0]) * len(vals[1]) > MAX_CHOICES:
            self._unres(mapid, c.addr, f"static-mon special: species/level/item unresolved: {self._why}")
            return
        sps, lvs, its = vals
        choice = {"choice": True} if len(sps) * len(lvs) * len(its) > 1 else {}
        for sp in sps:
            for lv in lvs:
                for it in its:
                    f = {"item": it, "item_name": self._name("item", it)} if it else {}
                    self._emit(m, origin, "static_mon", (c.addr, sp, lv, it), species=sp,
                               species_name=self._name("species", sp), level=lv, **f, **choice, **self._hide(origin))

    def _is_code_dispatcher(self, res) -> bool:
        """A script that opens a text-entry screen and dispatches on what was typed: a
        `special; waitstate; special` sequence (open the screen, then check the entry) followed by
        a long compare/branch chain on VAR_RESULT. Gifts reached from such a script come from the
        code-entry machinery (GameCube codes), which challenge runs forbid."""
        cs = sorted(res.cmds, key=lambda c: c.addr)
        has_entry = any(a.name == "special" and b.name == "waitstate" and d.name == "special"
                        for a, b, d in zip(cs, cs[1:], cs[2:]))
        n_cmp = sum(1 for c in cs if c.name == "compare_var_to_value" and c.args[0] == VAR_RESULT)
        return has_entry and n_cmp >= CODE_DISPATCH_MIN_BRANCHES

    # -- map ----------------------------------------------------------------------------
    def _origin(self, n: int, source: str, script: int, **kw) -> dict:
        return {"id": (source, n), "source": source, "script": script, **kw}

    def scan_map(self, m) -> None:
        rom = self.rom
        if m.events_ptr:
            if not rom.contains(m.events_ptr, 20):
                self._bad(m, "events pointer", m.events_ptr)
            else:
                self._scan_events(m)
        if m.scripts_ptr:
            if not rom.contains(m.scripts_ptr, 1):
                self._bad(m, "map scripts pointer", m.scripts_ptr)
            else:
                self._scan_map_scripts(m)

    def _array(self, m, ptr: int, count: int, size: int, what: str) -> bool:
        if count and not self.rom.contains(ptr, count * size):
            self._bad(m, what, ptr)
            return False
        return bool(count)

    def _scan_events(self, m) -> None:
        r = self.rom
        e = m.events_ptr
        no, _nw, nc, nb = r.bytes_at(e, 4)
        po, pc, pb = r.u32(e + EV_OBJ_PTR), r.u32(e + EV_COORD_PTR), r.u32(e + EV_BG_PTR)
        if self._array(m, po, no, OBJ_SIZE, "object events"):
            for i in range(no):
                a = po + i * OBJ_SIZE
                sc = r.u32(a + OBJ_SCRIPT)
                if not sc:
                    continue
                self._entry(m, self._origin(i, "object", sc, x=_s16(r.u16(a + OBJ_X)),
                                            y=_s16(r.u16(a + OBJ_Y)), object_id=r.u8(a + OBJ_LOCAL),
                                            flag=r.u16(a + OBJ_FLAG),
                                            obj_item=r.u16(a + OBJ_ITEM_OFF),
                                            obj_qty=r.u8(a + OBJ_QTY_OFF) & 0xF), sc)
        if self._array(m, pc, nc, COORD_SIZE, "coord events"):
            for i in range(nc):
                a = pc + i * COORD_SIZE
                sc = r.u32(a + CO_SCRIPT)
                if sc:
                    self._entry(m, self._origin(i, "coord", sc, x=_s16(r.u16(a + CO_X)),
                                                y=_s16(r.u16(a + CO_Y))), sc)
        if self._array(m, pb, nb, BG_SIZE, "bg events"):
            for i in range(nb):
                a = pb + i * BG_SIZE
                kind, x, y = r.u8(a + BG_KIND), _s16(r.u16(a + BG_X)), _s16(r.u16(a + BG_Y))
                if kind in BG_SCRIPT_KINDS:
                    sc = r.u32(a + BG_UNION)
                    if sc:
                        self._entry(m, self._origin(i, "bg", sc, x=x, y=y), sc)
                elif kind == BG_HIDDEN_ITEM:
                    v = r.u32(a + BG_UNION)
                    item, hid = v & 0xFFFF, v >> 16
                    if v >> 24:     # 1.15 packs item:11, id:13, quantity:7 (never 0), underfoot:1; before it ids stay under 256
                        item, hid = v & 0x7FF, v >> 11 & 0x1FFF
                    org = self._origin(i, "bg", 0, x=x, y=y)
                    self._emit(m, org, "hidden_item", (i,), hidden_item_id=hid,
                               flag=self.hidden_start + hid, flag_basis="rom" if self.hidden_code else "prior",
                               **self._item(item))
                elif kind != BG_SECRET_BASE:
                    self._unres(f"{m.group}.{m.num}", a, f"bg event kind {kind}")

    def _scan_map_scripts(self, m) -> None:
        r = self.rom
        p = m.scripts_ptr
        for i in range(MS_MAX):
            if not r.contains(p + 5 * i, 5):
                self._bad(m, "map script table", p + 5 * i)
                return
            ty, ptr = r.u8(p + 5 * i), r.u32(p + 5 * i + 1)
            if ty == 0:
                return
            if ty in MS_TABLE_TYPES:
                for j in range(TABLE_MAX):
                    if not r.contains(ptr + 8 * j, 8):
                        self._bad(m, "map script (var, value, script) table", ptr + 8 * j)
                        break
                    var, _val, sc = r.u16(ptr + 8 * j), r.u16(ptr + 8 * j + 2), r.u32(ptr + 8 * j + 4)
                    if var == 0:
                        break
                    self._entry(m, self._origin(i * 100 + j, "map_script", sc, script_type=ty), sc)
            else:
                self._entry(m, self._origin(i, "map_script", ptr, script_type=ty), ptr)

    def _entry(self, m, origin: dict, script: int) -> None:
        if not self.rom.contains(script):
            self._bad(m, f"{origin['source']} script", script)
            return
        self._scan_script(m, origin, script)


def scan(ctx) -> list[dict]:
    """Scan every map; one failing map is reported and does not stop the others."""
    sc = Scanner(ctx)
    for m in ctx.data["maps"]:
        try:
            sc.scan_map(m)
        except Exception as e:
            sc.errors.append((f"{m.group}.{m.num}", f"{type(e).__name__}: {e}"))
    _obstacle_items(ctx, sc.events)
    for t in ctx.data.get("trainers", []):
        t["maps"] = sc.trainer_maps.get(t["id"], [])
        if sc.stat_boost is not None:       # null: its scripts disagree or were not all read; no key: not extracted
            # a battle no map script starts has none when every call in the ROM was reached
            every = len(sc.boost_calls) == ctx.profile.rom_tables["stat_boost_native"]["count"]
            seen = sc.start_boosts.get(t["id"]) or [[] if every else None]
            t["start_boosts"] = seen[0] if all(b == seen[0] for b in seen) else None
    ctx.data["script_events"] = sc.events
    ctx.data["_scan"] = sc
    return sc.events


def _obstacle_items(ctx, events: list[dict]) -> None:
    """What a field-move obstacle's script (a rock for Rock Smash) hands out is no gift of an NPC: `obstacle_item`, with
    the `obstacle`; `choice` when it is one of several."""
    from pipeline.world.graph import obstacle_script_map

    gifts = [e for e in events if e["type"] == "gift_item" and e["source"] == "object"]
    if not gifts or not {"items", "moves"} <= set(ctx.profile.rom_tables):
        return
    found, _ = obstacle_script_map(ctx.rom, ctx.profile, Counter({int(e["script"], 16): 2 for e in gifts}))
    several = {s for s in found if len({e["item"] for e in gifts if int(e["script"], 16) == s}) > 1}
    for e in gifts:
        if (s := int(e["script"], 16)) in found:
            e.update(type="obstacle_item", obstacle=found[s], **({"choice": True} if s in several else {}))


def static_missing(rom: RomImage, cmds: dict, reached: set[int], n_species: int) -> list[tuple[int, int, int]]:
    """(address, species, level) of each vanilla `setwildbattle` (0xB6 species u16, level u8, item u16; pret
    asm/macros/event.inc) in the ROM that the map scan did not reach and that `setflag` then `dowildbattle` or
    `special` follow (pret's encounter scripts: setflag FLAG_SYS_CTRL_OBJ_DELETE; data that happens to match does not)."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    out = []
    op = next((o for o, c in cmds.items() if c["name"] == "setwildbattle"), None)
    if op is None:
        return out
    # lookahead: a false match on an earlier opcode byte must not consume the real command's bytes
    for m in re.finditer(rb"(?=" + re.escape(bytes([op])) + rb"(..)([\x01-\x64])(..))", data, re.S):
        a = ROM_BASE + m.start()
        sp = int.from_bytes(m[1], "little")
        if a in reached or not 0 < sp < n_species:
            continue
        x, names = a, []
        for _ in range(3):
            c = decode_at(rom, x, cmds)
            if c is None:
                break
            names.append(c.name)
            x += c.length
        if names[1:2] == ["setflag"] and names[2:3] in (["dowildbattle"], ["special"]):
            out.append((a, sp, m[2][0]))
    return out


def step_scripts(ctx) -> None:
    from pipeline.rom.extract.output import write_json

    events = scan(ctx)
    sc: Scanner = ctx.data.pop("_scan")
    write_json(ctx.rom_id, "script_events", events)
    write_json(ctx.rom_id, "trainers", ctx.data["trainers"])
    counts = Counter(e["type"] for e in events)
    ctx.report.table("scripts", {"events": len(events),
                                 **{f"events {k}": v for k, v in sorted(counts.items())},
                                 "evidence": ["objects, coord/bg events and map-script tables walked "
                                              "with the event-script decoder"]})
    r = ctx.report
    if sc._badge_marts:
        some = {i for _, lists in sc._badge_marts for ids in lists for i in ids} - {
            i for n in range(MART_LEVELS) for i in set.intersection(*(set(lists[n]) for _, lists in sc._badge_marts))}
        r.note("pokemart NULL: stock by badge count, " + ", ".join(f"{a:#010x}" for a, _ in sc._badge_marts)
               + (" (which one the game uses is not read; not listed, as not every table sells them: "
                  + ", ".join(str(sc._name("item", i)) for i in sorted(some)) + ")" if some else ""))
    if sc.hidden_code:
        r.note(f"hidden_item flags: the ROM's code adds {sc.hidden_start:#x} to the bg event's id before FlagGet at "
               + ", ".join(f"{a:#010x}" for a in sc.hidden_code))
    elif counts.get("hidden_item"):
        r.note(f"hidden_item flags are FLAG_HIDDEN_ITEMS_START ({FLAG_HIDDEN_ITEMS_START:#x}, a 1.9.3 prior, not anchored "
               "in this ROM) + the bg event's id: marked flag_basis \"prior\"")
    st = sc.starter
    r.check("starter table found", st is not None,
            f"sStarterMon at {st['addr']:#010x}: species {st['species']}, level {STARTER_LEVEL} (prior); gift_mon "
            f"choices emitted where a script sets FLAG_SYS_POKEMON_GET ({sc.pokemon_get:#x}); "
            + st["evidence"][0] if st else "no starter species table: starter choice not listed")
    fb = flag_bases(ctx.profile)
    mech = getattr(ctx.profile, "mechanics", None) or {}
    if "flag_bases" not in mech and "system_flags" in _layout_mechanics(ctx.profile):
        # read_state takes the trainer flags from the profile only: the engine data's base goes there once proven
        if proof := prove_trainer_flags(ctx.rom, ctx.tables, fb["trainer_flags_start"], badge_flags(ctx.profile)):
            mech["flag_bases"] = {**fb, "evidence": [proof, f"system_flags {fb['system_flags']:#x}: the engine data's "
                                                     "FLAG_SYS_POKEMON_GET (with the ROM's engine patch)"]}
        else:
            r.note(f"trainer flags: no code adds the engine data's TRAINER_FLAGS_START ({fb['trainer_flags_start']:#x}) "
                   "before FlagGet: not recorded, so the tools say beaten is unknown")
    own = "flag_bases" in (getattr(ctx.profile, "mechanics", None) or {})
    vanilla = getattr(ctx.profile, "layout", None) == "vanilla"     # the reference's are pokeemerald's own
    engine = not own and "system_flags" in _layout_mechanics(ctx.profile)
    r.check("flag bases from the profile", own or vanilla or engine,
            f"trainer flags {fb['trainer_flags_start']:#x}, system flags {fb['system_flags']:#x}"
            + ("" if own else ": the engine data's TRAINER_FLAGS_START and FLAG_SYS_POKEMON_GET (with the ROM's "
               "engine patch), compiled from the ROM's source" if engine else
               ": pret pokeemerald include/constants/flags.h:1343-1348 (TRAINER_FLAGS_START, "
               "SYSTEM_FLAGS), this ROM's engine" if vanilla else ": the base reference's, not checked on this ROM"))
    battles = {(e["map"], e.get("script")) for e in events if e["type"] == "trainer_battle"}
    setters = {f: [e for e in events if e["type"] == "badge" and e["flag"] == f] for f in sc.badge_of}
    from pipeline.rom.profile import load_anchors
    named = (load_anchors(ctx.rom_id).get("story") or {}).get("badge_boss") or {}    # no battle sets these badges
    bad = [f"{f:#x}: {len(es)} setters" if len(es) != 1 else f"{f:#x}: its script {es[0].get('script')} on map "
           f"{es[0]['map']} starts no trainer battle" for f, es in setters.items()
           if len(es) != 1 or (es[0]["map"], es[0].get("script")) not in battles and str(sc.badge_of[f]) not in named]
    r.check("each badge flag set by exactly one script, a trainer battle's", not bad,
            "; ".join(bad) or ", ".join(f"badge {sc.badge_of[f]} {f:#x} on map {es[0]['map']}" for f, es in setters.items())
            + "".join(f"; badge {b}: no battle, boss trainer {t} (anchors.json story.badge_boss)" for b, t in named.items()))
    for op, (addrs, (mapid, addr)) in sorted(sc.unknown_ops.items()):
        r.undecoded("script opcode", addr, f"opcode {op:#04x}: {len(addrs)} places; first on map {mapid}")
    for nat, (addrs, (mapid, addr)) in sorted(sc.native_calls.items()):
        r.undecoded("script native", addr,
                    f"callnative {nat:#010x}: {len(addrs)} places; first on map {mapid} "
                    "(inline data, if any, is not decoded)"
                    + (f"; path stopped at it in {len(sc.suspect[nat][0])} places "
                       "(following bytes do not decode)" if nat in sc.suspect else ""))
    for mapid, ptr, what in sc.bad_ptrs:
        r.undecoded("map pointer", ptr, f"map {mapid}: {what} outside the ROM")
    for mapid, addr, why in sc.unresolved:
        r.undecoded("script value", addr, f"map {mapid}: {why}")
    for mapid, n in sorted(sc.forbidden_unresolved.items()):
        r.undecoded("script value", 0, f"map {mapid}: {n} gifts in the cheat-code dispatcher have a "
                                       "species/item chosen by a compare chain on the typed code "
                                       "(forbidden in challenge runs, not decoded)")
    tagged = [e for e in events if e.get("forbidden")]
    if tagged:
        r.table("scripts forbidden", {"events tagged cheat_code": len(tagged),
                                      "by type": dict(Counter(e["type"] for e in tagged)),
                                      "maps": sorted({e["map"] for e in tagged}),
                                      "evidence": ["scripts that open a text-entry screen "
                                                   "(special; waitstate; special) and branch on the "
                                                   "result in >= 8 compare/goto pairs"]})
    if sc.vanilla:
        miss = static_missing(ctx.rom, sc.cmds, sc.static_addrs, int(ctx.profile.rom_tables["species"]["count"]))
        r.note("static_missing: " + ("; ".join(
            f"{sc._name('species', sp)} Lv{lv} (setwildbattle at 0x{a:08X})" for a, sp, lv in miss)
            + ": a `setwildbattle` found by its bytes, followed by `setflag` then `dowildbattle` or `special`, "
            "that no map script reaches (game code runs it, e.g. a field effect): not extracted, its area unknown"
            if miss else "none (every `setwildbattle; setflag; dowildbattle/special` in the ROM is reached by a map script)"))
    for mapid, err in sc.errors:
        r.check(f"scan map {mapid}", False, err)
    r.check("map scan covered every map", not sc.errors, f"{len(sc.errors)} maps failed")
