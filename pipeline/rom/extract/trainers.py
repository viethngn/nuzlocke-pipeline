"""Trainer table and parties.

Struct layout: pokeemerald-expansion 1.9.3 `struct Trainer` / `struct TrainerMon` are priors only.
Seaglass's layout (36-byte trainer, 32-byte party mon) was confirmed on decoded values; the
offsets below are the ones the anchors proved (D-055: anchors decide, headers do not).
"""
from __future__ import annotations

import struct

from pipeline.rom.charmap import decode_text
from pipeline.rom.tables import _display, _occurrences, _rom_bytes, find_name_table
from pipeline.world.rom_image import ROM_BASE, RomImage

# Trainer entry, 36 bytes. Same field order as 1.9.3 (aiFlags is u32 here, partySize last), but
# the name is 11 bytes and a flags byte sits before partySize; confirmed on decoded values.
T_AI_FLAGS, T_PARTY_PTR, T_ITEMS = 0x00, 0x04, 0x08
T_CLASS, T_MUSIC_GENDER, T_PIC, T_NAME, T_NAME_LEN, T_FLAGS, T_PARTY_SIZE = \
    0x10, 0x11, 0x12, 0x13, 11, 0x1E, 0x20
# Party mon (32 bytes): nickname ptr, EV ptr, IV word, moves[4], then u16 species/item/ability.
M_STRIDE = 32
M_NICK, M_EVS, M_IVS, M_MOVES, M_SPECIES, M_ITEM, M_ABILITY, M_LEVEL = 0, 4, 8, 12, 20, 22, 24, 26
M_TAIL = range(27, 32)        # ball, friendship, nature/gender/shiny, dynamax, tera: unused in Seaglass
MAX_PARTY = 6
CLASS_NAME_LEN = 13           # inline name; the 3 bytes after it in each 16-byte entry are not decoded
IV_STATS = ("hp", "atk", "def", "spe", "spa", "spd")
# rival's starter line -> the starter the player took (Mudkip rival = Torchic player, D-067)
RIVAL_LINES = {"Treecko": ("treecko", "grovyle", "sceptile"),
               "Torchic": ("torchic", "combusken", "blaziken"),
               "Mudkip": ("mudkip", "marshtomp", "swampert")}
PLAYER_FOR_RIVAL = {"Mudkip": "Torchic", "Torchic": "Treecko", "Treecko": "Mudkip"}
RIVAL_NAMES = ("brendan", "may")


def _in_rom(rom: RomImage, p: int, n: int = 1) -> bool:
    return ROM_BASE <= p and p + n <= ROM_BASE + len(rom)


def _name_ok(b: bytes) -> bool:
    end = b.find(0xFF)
    return 0 < end < T_NAME_LEN and "�" not in decode_text(b[:end + 1]) and \
        all(x in (0, 0xFF) for x in b[end + 1:])


def _entry_ok(rom: RomImage, a: int, stride: int) -> bool:
    """A trainer entry: a 1..6 mon party at an aligned in-ROM pointer and a clean name."""
    if not _in_rom(rom, a, stride):
        return False
    b = rom.bytes_at(a, stride)
    n, ptr = b[T_PARTY_SIZE], struct.unpack_from("<I", b, T_PARTY_PTR)[0]
    return 1 <= n <= MAX_PARTY and ptr % 4 == 0 and _in_rom(rom, ptr, n * M_STRIDE) \
        and _name_ok(b[T_NAME:T_NAME + T_NAME_LEN])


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
    count, q = 1, a + stride
    while _entry_ok(rom, q, stride):
        count += 1
        q += stride
    return {"addr": a, "stride": stride, "count": count,
            "evidence": [f"ROXANNE@{name_addr:#010x} BRAWLY@+{stride:#x}; entry = name - {T_NAME:#x}; "
                         f"walked back to the all-zero id 0 entry and forward over {count} entries "
                         "(party pointer in ROM, party size 1..6, clean name)",
                         "layout differs from 1.9.3: aiFlags u32 @0, party ptr @4, items u16[4] @8, "
                         "class @0x10, music/gender @0x11, pic @0x12, name @0x13 (11 bytes), "
                         "flags @0x1E (bit0 doubleBattle), partySize @0x20; "
                         f"party mon {M_STRIDE} bytes"]}


def _entry(rom: RomImage, table: dict, i: int) -> bytes:
    return rom.bytes_at(table["addr"] + i * table["stride"], table["stride"])


def find_trainer_class_names(rom: RomImage, tables=None) -> dict | None:
    """Class-name table (inline, fixed stride). Anchors: SIDNEY's class names ELITE FOUR and
    ROXANNE's class names LEADER; stride = string distance / class-id distance."""
    t = find_trainers(rom)
    if t is None:
        return None
    t = dict(t)
    classes = {}
    for n in ("SIDNEY", "ROXANNE"):
        for i in range(t["count"]):
            e = _entry(rom, t, i)
            if decode_text(e[T_NAME:T_NAME + T_NAME_LEN]).upper() == n:
                classes[n] = e[T_CLASS]
                break
    if len(classes) != 2 or classes["SIDNEY"] == classes["ROXANNE"]:
        return None
    data = _rom_bytes(rom)
    cs, cr = classes["SIDNEY"], classes["ROXANNE"]
    for es in _occurrences(data, _enc("ELITE FOUR")):
        for lo in _occurrences(data, _enc("LEADER")):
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


def _enc(s: str) -> bytes:
    from pipeline.rom.charmap import encode_text
    return encode_text(s)


def _name_ok_class(b: bytes) -> bool:
    """Inline class name: 0xFF-terminated, only padding after (PKMN glyphs aren't in the charmap)."""
    b = b[:CLASS_NAME_LEN]
    end = b.find(0xFF)
    return 0 < end < len(b) and b[0] != 0 and all(x in (0, 0xFF) for x in b[end + 1:])


def _class_text(b: bytes) -> str:
    """Class name; 0x53/0x54 are the PK/MN glyphs the charmap lacks ("PKMN TRAINER")."""
    end = b.find(0xFF)
    b = b[:end] if end >= 0 else b
    return _display("".join("PK" if x == 0x53 else "MN" if x == 0x54
                            else decode_text(bytes([x, 0xFF])) for x in b))


# -- decoding -------------------------------------------------------------------------------

class _Lookup:
    """Names/learnsets by id. RomTables bounds ids by the species *count* found at tables time
    (387 on Seaglass, whose real table runs past 1400 with empty gaps), so ids past it fall
    back to a direct read of the same table."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.t = ctx.tables
        self.rom = ctx.rom

    def _species_entry(self, id_: int) -> int | None:
        s = self.ctx.profile.rom_tables.get("species")
        if not s or id_ <= 0:
            return None
        a = int(str(s["addr"]), 0) + id_ * int(s["stride"])
        return a if _in_rom(self.rom, a, int(s["stride"])) else None

    def species_name(self, id_: int) -> str | None:
        try:
            return self.t.species(id_).name or None
        except Exception:
            a = self._species_entry(id_)
            if a is None:
                return None
            from pipeline.rom.tables import SPECIES_NAME_LEN, SPECIES_NAME_OFF
            raw = self.rom.bytes_at(a + SPECIES_NAME_OFF, SPECIES_NAME_LEN)
            if not _name_ok_class(raw):
                return None
            return _display(decode_text(raw)).strip() or None

    def learnset(self, id_: int) -> list[tuple[int, int]]:
        try:
            return self.t.learnset(id_)
        except Exception:
            a = self._species_entry(id_)
            off = ((self.ctx.profile.rom_tables.get("species") or {}).get("fields") or {}).get("levelUpLearnset")
            if a is None or off is None:
                return []
            p = self.rom.u32(a + int(off))
            out = []
            while _in_rom(self.rom, p, 4) and len(out) < 128:
                move, level = struct.unpack("<HH", self.rom.bytes_at(p, 4))
                if move == 0xFFFF:
                    break
                out.append((level, move))
                p += 4
            return out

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


def _decode_mon(ctx, lk: _Lookup, a: int) -> dict | None:
    rom = ctx.rom
    b = rom.bytes_at(a, M_STRIDE)
    nick, evs, ivw = struct.unpack_from("<III", b, 0)
    moves = [m for m in struct.unpack_from("<4H", b, M_MOVES) if m]
    sp, item, ability = struct.unpack_from("<3H", b, M_SPECIES)
    level = b[M_LEVEL]
    sname = lk.species_name(sp)
    if sname is None or not 1 <= level <= 100:
        ctx.report.undecoded("trainer_mon", a, f"species {sp} level {level}: not a valid party mon")
        return None
    if nick or evs or any(b[i] for i in M_TAIL):
        ctx.report.undecoded("trainer_mon_fields", a, "nickname/EV pointer or tail byte set: "
                             + b.hex(" "))
    computed = not moves
    if computed:
        moves = default_moves(lk.learnset(sp), level)
    mon = {"species": sp, "species_name": sname, "level": level, "moves": moves,
           "move_names": [lk.named("move", m) for m in moves], "computed_moves": computed,
           "item": item or None, "item_name": lk.named("item", item) if item else None,
           "ability": ability or None,
           "ability_name": lk.named("ability", ability) if ability else None}
    if ivw:
        mon["ivs"] = {s: ivw >> (5 * k) & 31 for k, s in enumerate(IV_STATS)}
    for kind, v in (("move", moves), ("item", [item] if item else []),
                    ("ability", [ability] if ability else [])):
        for x in v:
            if lk.named(kind, x) is None:
                ctx.report.undecoded(f"trainer_mon_{kind}", a, f"{kind} id {x} has no name")
    return mon


def _starter_tag(party: list[dict]) -> str | None:
    for line, names in RIVAL_LINES.items():
        if any(m["species_name"].lower() in names for m in party):
            return PLAYER_FOR_RIVAL[line]
    return None


def decode_trainers(ctx) -> list[dict]:
    rom = ctx.rom
    prof = ctx.profile.rom_tables
    t = {"addr": int(str(prof["trainers"]["addr"]), 0), "stride": int(prof["trainers"]["stride"]),
         "count": int(prof["trainers"]["count"])}
    classes = prof.get("trainer_class_names")
    lk = _Lookup(ctx)
    out = []
    for i in range(t["count"]):
        a = t["addr"] + i * t["stride"]
        b = rom.bytes_at(a, t["stride"])
        n = b[T_PARTY_SIZE]
        ptr = struct.unpack_from("<I", b, T_PARTY_PTR)[0]
        cls = b[T_CLASS]
        cname = None
        if classes and cls < int(classes["count"]):
            ca, cs = int(str(classes["addr"]), 0), int(classes["stride"])
            cname = _class_text(rom.bytes_at(ca + cls * cs, min(cs, CLASS_NAME_LEN)))
        items = [x for x in struct.unpack_from("<4H", b, T_ITEMS) if x]
        party: list[dict] = []
        if n and (ptr % 4 or not _in_rom(rom, ptr, n * M_STRIDE)):
            ctx.report.undecoded("trainer_party", a + T_PARTY_PTR,
                                 f"trainer {i}: party pointer {ptr:#010x} (size {n}) is outside the ROM")
        else:
            for k in range(n):
                mon = _decode_mon(ctx, lk, ptr + k * M_STRIDE)
                if mon:
                    party.append(mon)
        name = _display(decode_text(b[T_NAME:T_NAME + T_NAME_LEN])).strip()
        tr = {"id": i, "class": cls, "class_name": cname, "name": name,
              "double": bool(b[T_FLAGS] & 1),
              "ai_flags": struct.unpack_from("<I", b, T_AI_FLAGS)[0],
              "items": [{"item": x, "item_name": lk.named("item", x)} for x in items],
              "party": party, "party_ptr": f"0x{ptr:08X}" if ptr else None, "maps": []}
        if name.lower() in RIVAL_NAMES:
            tag = _starter_tag(party)
            if tag:
                tr["variant"] = {"starter": tag}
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
    leader = next((x for x in trainers if x["name"].lower() == "roxanne"), None)
    ctx.report.check("trainer anchor Roxanne is a Leader with a party",
                     bool(leader and leader["class_name"] == "Leader" and leader["party"]))
    empty = sum(1 for x in trainers[1:] if not x["party"])
    ctx.report.check("every trainer after id 0 has a party", empty == 0, f"{empty} without")
    tagged = sum(1 for x in trainers if "variant" in x)
    ctx.report.check("rival starter variants tagged", tagged > 0, f"{tagged} rival trainers tagged")
