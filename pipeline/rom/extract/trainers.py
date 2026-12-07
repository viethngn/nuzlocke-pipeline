"""Trainer table and parties.

Struct layout: pokeemerald-expansion 1.9.3 `struct Trainer` / `struct TrainerMon` are priors only.
Seaglass's layout (36-byte trainer, 32-byte party mon) was confirmed on decoded values; the
offsets below are the ones the anchors proved (D-055: anchors decide, headers do not).
"""
from __future__ import annotations

import struct
import zlib

from pipeline.battle.state import NATURES
from pipeline.rom.charmap import decode_text, encode_text
from pipeline.rom.symbols import rom_symbols
from pipeline.rom.tables import _bf, _display, _occurrences, _rom_bytes, find_name_table, from_layout
from pipeline.world.rom_image import ROM_BASE, RomImage

# Trainer entry, 36 bytes. Same field order as 1.9.3 (aiFlags is u32 here, partySize last), but
# the name is 11 bytes and a flags byte sits before partySize; confirmed on decoded values.
T_AI_FLAGS, T_PARTY_PTR, T_ITEMS = 0x00, 0x04, 0x08
T_CLASS, T_MUSIC_GENDER, T_PIC, T_NAME, T_NAME_LEN, T_FLAGS, T_PARTY_SIZE = \
    0x10, 0x11, 0x12, 0x13, 11, 0x1E, 0x20
# Party mon (32 bytes): nickname ptr, EV ptr, IV word, moves[4], then u16 species/item/ability.
M_STRIDE = 32
M_NICK, M_EVS, M_IVS, M_MOVES, M_SPECIES, M_ITEM, M_ABILITY, M_LEVEL = 0, 4, 8, 12, 20, 22, 24, 26
M_TAIL = range(27, 32)        # ball, friendship, nature/gender/shiny, tera/gigantamax, dynamax level: all 0 in Seaglass
M_NATURE, NATURE_BITS = 29, 0x1F   # byte 29: nature bits 0-4 (game order, 0 = Hardy), gender 5-6, shiny 7
MAX_PARTY = 6
MAX_EMPTY_RUN = 8             # placeholder trainers in a row the forward walk steps over
CLASS_NAME_LEN = 13           # inline name; the 3 bytes after it in each 16-byte entry are not decoded
IV_STATS = ("hp", "atk", "def", "spe", "spa", "spd")
F_TRAINER_FEMALE = 0x80       # T_MUSIC_GENDER bit 7 (1.9.3 include/data.h:87, include/constants/trainers.h:371)


def _name_ok(b: bytes) -> bool:
    end = b.find(0xFF)
    return 0 < end < T_NAME_LEN and "�" not in decode_text(b[:end + 1]) and \
        all(x in (0, 0xFF) for x in b[end + 1:])


def _entry_ok(rom: RomImage, a: int, stride: int) -> bool:
    """A trainer entry: a 1..6 mon party at an aligned in-ROM pointer and a clean name."""
    if not rom.contains(a, stride):
        return False
    b = rom.bytes_at(a, stride)
    n, ptr = b[T_PARTY_SIZE], struct.unpack_from("<I", b, T_PARTY_PTR)[0]
    return 1 <= n <= MAX_PARTY and ptr % 4 == 0 and rom.contains(ptr, n * M_STRIDE) \
        and _name_ok(b[T_NAME:T_NAME + T_NAME_LEN])


def _empty_ok(rom: RomImage, a: int, stride: int) -> bool:
    """A placeholder trainer: party size 0, no party pointer or an aligned in-ROM one, an empty or clean name."""
    if not rom.contains(a, stride):
        return False
    b = rom.bytes_at(a, stride)
    ptr = struct.unpack_from("<I", b, T_PARTY_PTR)[0]
    name = b[T_NAME:T_NAME + T_NAME_LEN]
    return b[T_PARTY_SIZE] == 0 and (ptr == 0 or (ptr % 4 == 0 and rom.contains(ptr))) \
        and (name[0] == 0xFF or _name_ok(name))


def _is_id0(rom: RomImage, a: int, stride: int) -> bool:
    b = rom.bytes_at(a, stride)
    return not any(b[:T_NAME]) and b[T_NAME] in (0, 0xFF) and not any(b[T_FLAGS:])


def find_trainers(rom: RomImage, tables=None) -> dict | None:
    """Locate the trainer table. Anchor: the inline names ROXANNE then BRAWLY at one stride;
    id 0 is the all-zero entry found by walking back, the count by walking forward."""
    hit = find_name_table(rom, "ROXANNE", "BRAWLY", T_NAME_LEN)
    if hit is None:
        return None
    name_addr, stride = hit
    a = name_addr - T_NAME
    if not _entry_ok(rom, a, stride):
        return None
    while a - stride >= ROM_BASE and not _is_id0(rom, a, stride):
        a -= stride
        if not _entry_ok(rom, a, stride) and not _is_id0(rom, a, stride):
            return None
    if not _is_id0(rom, a, stride):
        return None
    count, q, gap, skipped = 1, a + stride, 0, 0
    while True:
        if _entry_ok(rom, q, stride):
            count, skipped, gap = count + 1 + gap, skipped + gap, 0
        elif gap < MAX_EMPTY_RUN and _empty_ok(rom, q, stride):
            gap += 1                      # a placeholder (party size 0): kept only when a real entry follows
        else:
            break
        q += stride
    return {"addr": a, "stride": stride, "count": count,
            "evidence": [f"ROXANNE@{name_addr:#010x} BRAWLY@+{stride:#x}; entry = name - {T_NAME:#x}; "
                         f"walked back to the all-zero id 0 entry and forward over {count} entries "
                         "(party pointer in ROM, party size 1..6, clean name; "
                         f"{skipped} empty placeholder entries inside the table kept, up to {MAX_EMPTY_RUN} in a row)",
                         "layout differs from 1.9.3: aiFlags u32 @0, party ptr @4, items u16[4] @8, "
                         "class @0x10, music/gender @0x11, pic @0x12, name @0x13 (11 bytes), "
                         "flags @0x1E (bit0 doubleBattle), partySize @0x20; "
                         f"party mon {M_STRIDE} bytes"]}


def _entry(rom: RomImage, table: dict, i: int) -> bytes:
    return rom.bytes_at(table["addr"] + i * table["stride"], table["stride"])


def find_trainer_class_names(rom: RomImage, tables=None, trainers: dict | None = None) -> dict | None:
    """Class-name table (inline, fixed stride). Anchors: SIDNEY's class names ELITE FOUR and
    ROXANNE's class names LEADER; stride = string distance / class-id distance."""
    t = dict(trainers) if trainers else find_trainers(rom)
    if t is None:
        return None
    t = dict(t)
    t["addr"] = int(str(t["addr"]), 0)
    classes = {}
    for n in ("SIDNEY", "ROXANNE"):
        for i in range(t["count"]):
            e = _entry(rom, t, i)
            if decode_text(e[T_NAME:T_NAME + T_NAME_LEN]).upper() == n:
                classes[n] = e[T_CLASS]
                break
    if len(classes) != 2 or classes["SIDNEY"] == classes["ROXANNE"]:
        return None
    return _class_table(rom, classes["SIDNEY"], classes["ROXANNE"])


def _class_table(rom: RomImage, cs: int, cr: int) -> dict | None:
    """The inline class-name table holding ELITE FOUR at class id `cs` and LEADER at `cr`."""
    data = _rom_bytes(rom)
    for es in _occurrences(data, encode_text("ELITE FOUR")):
        for lo in _occurrences(data, encode_text("LEADER")):
            d = lo - es
            if d == 0 or d % (cr - cs):
                continue
            stride = d // (cr - cs)
            base = lo - cr * stride
            if 8 <= stride <= 64 and base >= 0 and es - cs * stride == base:
                count = 0
                while base + (count + 1) * stride <= len(data) and \
                        _name_ok_class(data[base + count * stride:base + (count + 1) * stride]):
                    count += 1
                if count > max(cs, cr):
                    return {"addr": ROM_BASE + base, "stride": stride, "count": count,
                            "evidence": [f"ELITE FOUR@{ROM_BASE + es:#010x} (class of SIDNEY = {cs}) "
                                         f"LEADER@{ROM_BASE + lo:#010x} (class of ROXANNE = {cr}); "
                                         f"stride {stride:#x} = distance / class-id distance; "
                                         "inline strings, 0xFF terminated"]}
    return None


def _name_ok_class(b: bytes) -> bool:
    """Inline class name: 0xFF-terminated, only padding after."""
    b = b[:CLASS_NAME_LEN]
    end = b.find(0xFF)
    return 0 < end < len(b) and b[0] != 0 and all(x in (0, 0xFF) for x in b[end + 1:])


# -- vanilla pokeemerald (M6): 40-byte struct Trainer, party mons of 8 or 16 bytes by partyFlags -----------------
# ids and counts are vanilla Emerald's (pret include/constants/opponents.h:265,269,864; gTrainerClassNames[][13] in
# include/data.h:138, .sym size 0x35A = 66 x 13). shortcut: fixed to Emerald; another vanilla-layout ROM needs its own.
V_SIDNEY, V_ROXANNE, V_TRAINERS_COUNT, V_CLASS_STRIDE, V_CLASS_COUNT = 261, 265, 855, 13, 66


def _symbol(rom: RomImage, name: str, ok) -> tuple[int | None, list[str]]:
    """The pret symbol's address when it passes `ok`, with its evidence; else None and why."""
    sha1, syms = rom_symbols(rom)
    addr = syms.get(name)
    if addr is not None and ok(addr):
        return addr, [f"pret symbols {sha1}: {name}"]
    return None, [f"pret symbol {name} 0x{addr:08X} failed its anchor check"] if addr is not None else []


def find_trainers_vanilla(rom: RomImage, layout) -> dict | None:
    """gTrainers by its pret symbol, checked: entry 265 is ROXANNE with 3 mons, 266 BRAWLY; else the same anchors
    by name (ROXANNE, BRAWLY one entry apart)."""
    T = layout.structs["trainer"]
    st = T["size"]

    def ok(a: int) -> bool:
        e = a + V_ROXANNE * st
        return rom.contains(e, 2 * st) and rom.bytes_at(e + T["name"], 8) == encode_text("ROXANNE") \
            and rom.bytes_at(e + st + T["name"], 7) == encode_text("BRAWLY") and rom.u8(e + T["party_size"]) == 3
    addr, ev = _symbol(rom, "gTrainers", ok)
    if addr is None:
        hit = find_name_table(rom, "ROXANNE", "BRAWLY", T["name_len"])
        if hit is None or hit[1] != st or not ok(hit[0] - T["name"] - V_ROXANNE * st):
            return None
        addr = hit[0] - T["name"] - V_ROXANNE * st
        ev.append(f"ROXANNE@{hit[0]:#010x} BRAWLY@+{st:#x}; table = ROXANNE's entry - {V_ROXANNE} x {st}")
    return {"addr": addr, "stride": st, "count": V_TRAINERS_COUNT, "evidence": ev + [
        f"pokeemerald struct Trainer ({st} bytes, layout_pokeemerald.json); party mon 8 or 16 bytes by partyFlags; "
        f"count {V_TRAINERS_COUNT} = TRAINERS_COUNT"]}


def find_trainer_class_names_vanilla(rom: RomImage, layout, trainers: dict | None = None) -> dict | None:
    """gTrainerClassNames by its pret symbol, checked: SIDNEY's class names ELITE FOUR and ROXANNE's LEADER;
    else the expansion anchor search on those two."""
    t = trainers or find_trainers_vanilla(rom, layout)
    if t is None:
        return None
    base, st, off = int(str(t["addr"]), 0), int(t["stride"]), layout.structs["trainer"]["trainer_class"]
    cs, cr = rom.u8(base + V_SIDNEY * st + off), rom.u8(base + V_ROXANNE * st + off)

    def ok(a: int) -> bool:
        return rom.bytes_at(a + cs * V_CLASS_STRIDE, 11) == encode_text("ELITE FOUR") \
            and rom.bytes_at(a + cr * V_CLASS_STRIDE, 7) == encode_text("LEADER")
    addr, ev = _symbol(rom, "gTrainerClassNames", ok)
    if addr is not None:
        return {"addr": addr, "stride": V_CLASS_STRIDE, "count": V_CLASS_COUNT, "evidence": ev + [
            f"class {cs} (SIDNEY's) = ELITE FOUR, class {cr} (ROXANNE's) = LEADER; inline 13-byte names"]}
    hit = _class_table(rom, cs, cr)
    if hit is None or hit["stride"] != V_CLASS_STRIDE:
        return None
    return hit | {"count": V_CLASS_COUNT, "evidence": ev + hit["evidence"]}


# -- expansion 1.15.2 on (from_layout): gTrainers[DIFFICULTY_COUNT][TRAINERS_COUNT], struct sizes from the layout ----
# row names by enum DifficultyLevel (1.15.2 include/constants/difficulty.h: EASY, NORMAL, HARD)
DIFFICULTY_NAMES = ("easy", "normal", "hard")


def _layout_entry_ok(rom: RomImage, a: int, T: dict, msize: int, filled: bool) -> bool:
    """A Trainer entry: party size 0..6, a party pointer 0 with no party, else aligned with the mons in ROM."""
    n, ptr = rom.u8(a + T["party_size"]), rom.u32(a + T["party"])
    if n > MAX_PARTY:
        return False
    if not ptr:
        return not filled
    return ptr % 4 == 0 and rom.contains(ptr, max(n, 1) * msize) and (n > 0 or not filled)


def find_trainers_layout(rom: RomImage, layout, anchor: dict) -> dict | None:
    """The Normal row of gTrainers. Anchor (anchors.json): a trainer's name and id. Every entry of every difficulty
    row must pass the shape check (party size 0..6, party pointer 0 or in ROM), id 0 of the Normal row is empty."""
    T, msize = layout.structs["trainer"], layout.structs["party_mon"]["size"]
    st, count, rows, norm = T["size"], T["count"], T["difficulty_rows"], T["difficulty_default"]
    name, tid = anchor["name"], int(anchor["id"])
    data, needle = _rom_bytes(rom), encode_text(name)
    for occ in _occurrences(data, needle):
        a = ROM_BASE + occ - T["name"]
        base = a - tid * st                       # the Normal row
        top = base - norm * count * st
        if top < ROM_BASE or not rom.contains(top, rows * count * st) or rom.u32(base + T["party"]) \
                or not _layout_entry_ok(rom, a, T, msize, True) or not rom.u8(a + T["party_size"]):
            continue
        if not all(_layout_entry_ok(rom, top + i * st, T, msize, False) for i in range(rows * count)):
            continue
        return {"addr": base, "stride": st, "count": count, "evidence": [
            f"{name}@{ROM_BASE + occ:#010x} = trainer {tid} of the Normal row (anchors.json); "
            f"row = entry - {tid} x {st}",
            f"gTrainers[{rows}][{count}] at {top:#010x} (layout: Trainer {st} bytes, TRAINERS_COUNT {count}, "
            f"Normal = row {norm}); all {rows * count} entries have party size 0..6 and a party pointer 0 or in ROM; "
            f"party mon {msize} bytes"]}
    return None


def find_trainer_class_names_layout(rom: RomImage, layout, anchor: dict, trainers: dict | None = None) -> dict | None:
    """gTrainerClasses (TrainerClass from the layout: inline name, money, ball). Anchor: the anchor trainer's class
    id names anchor["class"]; entries 0..TRAINER_CLASS_COUNT-1 all hold a clean name."""
    C = layout.structs["trainer_class"]
    t = trainers or find_trainers_layout(rom, layout, anchor)
    if t is None or "class" not in anchor:
        return None
    entry = int(str(t["addr"]), 0) + int(anchor["id"]) * int(t["stride"])
    cls = rom.u8(entry + layout.structs["trainer"]["trainer_class"])
    data, st, n = _rom_bytes(rom), C["size"], C["count"]
    for occ in _occurrences(data, encode_text(anchor["class"])):
        base = occ - cls * st
        if base >= 0 and base + n * st <= len(data) and \
                all(_name_ok_class(data[base + i * st:base + i * st + C["name_len"]]) for i in range(n)):
            return {"addr": ROM_BASE + base, "stride": st, "count": n, "evidence": [
                f"{anchor['class']}@{ROM_BASE + occ:#010x} = class {cls} of {anchor['name']} (anchors.json); "
                f"TrainerClass {st} bytes x TRAINER_CLASS_COUNT {n} (layout), every name inline and 0xFF terminated"]}
    return None


# -- decoding -------------------------------------------------------------------------------

class _Lookup:
    """Names and learnsets by id through ctx.tables; a blank name or a lookup error is None."""

    def __init__(self, ctx):
        self.t = ctx.tables

    def species_name(self, id_: int) -> str | None:
        try:
            return self.t.species(id_).name.strip() or None
        except Exception:
            return None

    def abilities(self, id_: int) -> tuple:
        try:
            return tuple(self.t.species(id_).abilities)
        except Exception:
            return ()

    def learnset(self, id_: int) -> list[tuple[int, int]]:
        try:
            return self.t.learnset(id_)
        except Exception:
            return []

    def named(self, kind: str, id_: int) -> str | None:
        try:
            return getattr(self.t, kind)(id_).name
        except Exception:
            return None


def default_moves(learnset: list[tuple[int, int]], level: int) -> list[int]:
    """The game's initial moveset: level-up moves up to `level` in learn order, a full set
    drops the oldest. Level-0 (on-evolution) entries are not taught at creation."""
    moves: list[int] = []
    for lv, mv in learnset:
        if lv > level:
            break
        if lv == 0 or mv in moves:
            continue
        if len(moves) == 4:
            moves.pop(0)
        moves.append(mv)
    return moves


_M_LAYOUT = {"nickname": M_NICK, "evs": M_EVS, "ivs": M_IVS, "moves": M_MOVES, "species": M_SPECIES,
             "held_item": M_ITEM, "ability": M_ABILITY, "level": M_LEVEL, "nature": [M_NATURE, 0, 5]}


def _decode_mon(ctx, lk: _Lookup, a: int, P: dict | None = None) -> dict | None:
    """One TrainerMon at a: offsets from the layout's party_mon P when given, else 1.9.3's (the M_* constants)."""
    rom, layout, o = ctx.rom, P is not None, P or _M_LAYOUT
    b = rom.bytes_at(a, M_STRIDE)
    nick, evs, ivw = (struct.unpack_from("<I", b, o[k])[0] for k in ("nickname", "evs", "ivs"))
    moves = [m for m in struct.unpack_from("<4H", b, o["moves"]) if m]
    sp, item, ability = (struct.unpack_from("<H", b, o[k])[0] for k in ("species", "held_item", "ability"))
    level = b[o["level"]]
    sname = lk.species_name(sp)
    if sname is None or not 1 <= level <= 100:
        ctx.report.undecoded("trainer_mon", a, f"species {sp} level {level}: not a valid party mon")
        return None
    nature = _bf(rom, a, o["nature"])
    # 1.15.2 fills ball, friendship, gender, tera and dynamax level by default (not decoded): only 1.9.3 checks them
    if nick or evs or (not layout and (any(b[i] for i in M_TAIL if i != M_NATURE) or b[M_NATURE] & ~NATURE_BITS)) \
            or nature >= len(NATURES):
        ctx.report.undecoded("trainer_mon_fields", a, "nickname/EV pointer, tail byte or nature out of range set: "
                             + b.hex(" "))
    basis = None
    rule = ((ctx.profile.mechanics or {}).get("trainer_ability") or {}).get("kind")
    if not ability and rule == "crc32_slot" and (slots := lk.abilities(sp)):
        # the engine's own pick (profile mechanics.trainer_ability): slot CRC32(the 32 bytes) % 3, stepping down
        # one slot while it is empty (expansion 1.9.3 battle_main.c, B_TRAINER_MON_RANDOM_ABILITY)
        h = zlib.crc32(b) % 3
        while h and not slots[h]:
            h -= 1
        ability = slots[h]
        basis = "rule" if ability else None
    computed = not moves
    if computed:
        moves = default_moves(lk.learnset(sp), level)
    mon = {"species": sp, "species_name": sname, "level": level, "moves": moves,
           "move_names": [lk.named("move", m) for m in moves], "computed_moves": computed,
           "item": item or None, "item_name": lk.named("item", item) if item else None,
           "ability": ability or None,
           "ability_name": lk.named("ability", ability) if ability else None,
           "nature": NATURES[nature] if nature < len(NATURES) else None}
    if basis:
        mon["ability_basis"] = basis
    if ivw:
        mon["ivs"] = {s: ivw >> (5 * k) & 31 for k, s in enumerate(IV_STATS)}
    for kind, v in (("move", moves), ("item", [item] if item else []),
                    ("ability", [ability] if ability else [])):
        for x in v:
            if lk.named(kind, x) is None:
                ctx.report.undecoded(f"trainer_mon_{kind}", a, f"{kind} id {x} has no name")
    return mon


def _decode_vanilla_mon(ctx, lk: _Lookup, a: int, flags: int, P: dict) -> dict | None:
    """pokeemerald TrainerMon*: iv u16, lvl, species; held item when flags & 2; moves[4] when flags & 1. Nature and
    ability are not stored (the game derives them from a generated personality): left None."""
    b = ctx.rom.bytes_at(a, P["size"][str(flags)])
    iv, level, sp = struct.unpack_from("<H", b, P["ivs"])[0], b[P["level"]], struct.unpack_from("<H", b, P["species"])[0]
    item = struct.unpack_from("<H", b, P["held_item"])[0] if flags & 2 else 0
    moves = [m for m in struct.unpack_from("<4H", b, P["moves"][str(flags)]) if m] if flags & 1 else []
    sname = lk.species_name(sp)
    if sname is None or not 1 <= level <= 100:
        ctx.report.undecoded("trainer_mon", a, f"species {sp} level {level}: not a valid party mon")
        return None
    computed = not moves
    if computed:
        moves = default_moves(lk.learnset(sp), level)
    mon = {"species": sp, "species_name": sname, "level": level, "moves": moves,
           "move_names": [lk.named("move", m) for m in moves], "computed_moves": computed,
           "item": item or None, "item_name": lk.named("item", item) if item else None,
           "ability": None, "ability_name": None, "nature": None}
    if iv:      # every stat gets iv * 31 / 255 (pret src/battle_main.c:2013 CreateNPCTrainerParty fixedIV)
        mon["ivs"] = {s: iv * 31 // 255 for s in IV_STATS}
    for kind, v in (("move", moves), ("item", [item] if item else [])):
        for x in v:
            if lk.named(kind, x) is None:
                ctx.report.undecoded(f"trainer_mon_{kind}", a, f"{kind} id {x} has no name")
    return mon


# expansion (Seaglass) trainer offsets under the layout spec's key names
_EXP_TRAINER = {"party_size": T_PARTY_SIZE, "party": T_PARTY_PTR, "trainer_class": T_CLASS, "items": T_ITEMS,
                "name": T_NAME, "name_len": T_NAME_LEN, "music_gender": T_MUSIC_GENDER, "double_battle": T_FLAGS,
                "ai_flags": T_AI_FLAGS}


def decode_trainers(ctx) -> list[dict]:
    rom = ctx.rom
    prof = ctx.profile.rom_tables
    t = {"addr": int(str(prof["trainers"]["addr"]), 0), "stride": int(prof["trainers"]["stride"]),
         "count": int(prof["trainers"]["count"])}
    classes = prof.get("trainer_class_names")
    lk = _Lookup(ctx)
    vanilla, layout = ctx.profile.layout == "vanilla", from_layout(ctx.profile)
    if vanilla or layout:
        from pipeline.rom.layout import load_layout
        L = load_layout(ctx.profile).structs
        T, P = L["trainer"], L["party_mon"]
    else:
        T = _EXP_TRAINER
    row = t["count"] * t["stride"]

    def party_of(i: int, b: bytes, a: int) -> tuple[list[dict], int]:
        n = b[T["party_size"]]
        ptr = struct.unpack_from("<I", b, T["party"])[0]
        flags = None
        if vanilla:
            flags = b[T["party_flags"]]
            msize = P["size"].get(str(flags), 0)
            decode = lambda q: _decode_vanilla_mon(ctx, lk, q, flags, P)     # noqa: E731
        else:
            msize = P["size"] if layout else M_STRIDE      # 1.15.2: 36 bytes, the first 32 as 1.9.3's (tags after)
            decode = lambda q: _decode_mon(ctx, lk, q, P if layout else None)     # noqa: E731
        party: list[dict] = []
        if n and (not msize or ptr % 4 or not rom.contains(ptr, n * msize)):
            ctx.report.undecoded("trainer_party", a + T["party"],
                                 f"trainer {i}: party pointer {ptr:#010x} (size {n}) is outside the ROM" if msize
                                 else f"trainer {i}: partyFlags {flags} names no party-mon variant")
        else:
            for k in range(n):
                mon = decode(ptr + k * msize)
                if mon:
                    party.append(mon)
        return party, ptr

    out = []
    for i in range(t["count"]):
        a = t["addr"] + i * t["stride"]
        b = rom.bytes_at(a, t["stride"])
        n = b[T["party_size"]]
        cls = b[T["trainer_class"]]
        cname = None
        if classes and cls < int(classes["count"]):
            ca, cs = int(str(classes["addr"]), 0), int(classes["stride"])
            cname = _display(decode_text(rom.bytes_at(ca + cls * cs, min(cs, CLASS_NAME_LEN))))
        items = [x for x in struct.unpack_from("<4H", b, T["items"]) if x]
        party, ptr = party_of(i, b, a)
        name = _display(decode_text(b[T["name"]:T["name"] + T["name_len"]])).strip()
        if layout:      # bitfields [byte, bit, width]; battleType 1 = TRAINER_BATTLE_TYPE_DOUBLES (data.h:88)
            female, double = _bf(rom, a, T["gender"]) == 1, _bf(rom, a, T["battle_type"]) == 1
            ai = struct.unpack_from("<Q", b, T["ai_flags"])[0]
        else:
            female, double = bool(b[T["music_gender"]] & F_TRAINER_FEMALE), bool(b[T["double_battle"]] & 1)
            ai = struct.unpack_from("<I", b, T["ai_flags"])[0]
        tr = {"id": i, "class": cls, "class_name": cname, "name": name,
              "gender": "female" if female else "male",
              "double": double,
              "ai_flags": ai,
              "items": [{"item": x, "item_name": lk.named("item", x)} for x in items],
              "party": party, "party_ptr": f"0x{ptr:08X}" if ptr else None, "maps": []}
        if i and n == 0:
            tr["placeholder"] = True          # party size 0: an unused slot inside the table, not a decode failure
        if layout:      # other difficulty rows: the game uses one only when its party pointer is set, else Normal
            for r, dname in enumerate(DIFFICULTY_NAMES[:T["difficulty_rows"]]):
                ra = a + (r - T["difficulty_default"]) * row
                rb = rom.bytes_at(ra, t["stride"])
                if r != T["difficulty_default"] and struct.unpack_from("<I", rb, T["party"])[0]:
                    tr.setdefault("difficulty", {})[dname] = {"party": party_of(i, rb, ra)[0]}
        out.append(tr)
    return out


def run_trainers_step(ctx) -> None:
    from pipeline.rom.extract.output import write_json
    trainers = decode_trainers(ctx)
    ctx.data["trainers"] = trainers
    write_json(ctx.rom_id, "trainers", trainers)
    t = ctx.profile.rom_tables["trainers"]
    ctx.report.table("trainers", {"count": len(trainers), "stride": t["stride"],
                                  "evidence": t.get("evidence", [])})
    from pipeline.rom.profile import load_anchors
    a = load_anchors(ctx.rom_id).get("trainer") or {"name": "ROXANNE", "class": "LEADER"}
    name, cls = _display(a["name"]), _display(a["class"])
    leader = next((x for x in trainers if x["name"].lower() == name.lower()), None)
    ctx.report.check(f"trainer anchor {name} is a {cls} with a party",
                     bool(leader and leader["class_name"] == cls and leader["party"]))
    empty = sum(1 for x in trainers[1:] if not x["party"] and not x.get("placeholder"))
    ctx.report.check("every trainer after id 0 has a party", empty == 0, f"{empty} without")
    holes = [x["id"] for x in trainers if x.get("placeholder")]
    if holes:
        ctx.report.note(f"placeholder trainers (party size 0) inside the table: {holes}")
