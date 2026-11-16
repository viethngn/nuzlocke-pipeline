"""Map-script scan: per map, the trainer battles, item balls, hidden items, NPC gifts, shops,
gift/static Pokemon and badges reachable from its events and map scripts.

Struct layouts: pokeemerald-expansion 1.9.3 (MapEvents, ObjectEventTemplate, CoordEvent, BgEvent,
map-script table); the object/coord/bg layouts were confirmed on decoded Seaglass values.
"""
from __future__ import annotations

import re
import struct
from collections import Counter

from pipeline.rom.extract.items import is_tm, tm_moves
from pipeline.rom.extract.script import (
    Cmd, FLOW_STOP, createmon_extra_len, decode_at, find_std_scripts, load_cmds, walk,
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
FLAG_HIDDEN_ITEMS_START = 0x1F4                 # 1.9.3 include/constants/flags.h
FLAG_BADGE01_GET = 0x867                        # SYSTEM_FLAGS (0x860) + 0x7 .. +0xE
BADGE_FLAGS = {FLAG_BADGE01_GET + i: i + 1 for i in range(8)}
# map-script types (1.9.3 constants/map_scripts.h); 2 and 4 are (var u16, value u16, script ptr) tables
MS_TABLE_TYPES = {2, 4}
MS_MAX = 16
TABLE_MAX = 64
STD_OBTAIN_ITEM, STD_FIND_ITEM = 0, 1
VAR_ITEM, VAR_AMOUNT = 0x8000, 0x8001
LOOKBACK = 48                                    # bytes before a createmon to look for var setters
SUSPECT_LOOKAHEAD = 4                          # commands after a native that must decode
FLAG_LOOKAHEAD = 12                              # commands after a giveitem searched for setflag
MART_MAX = 128
CREATEMON_RE = re.compile(rb"\x23(....)\x00\x06", re.S)


def find_createmon_native(rom: RomImage) -> dict | None:
    """ScrCmd_createmon: the pointer shared by the `callnative X; <side=0, slot=6>` sequences of
    givemon (the most common callnative target followed by the 00 06 inline header)."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    cnt: Counter = Counter(struct.unpack("<I", m.group(1))[0] for m in CREATEMON_RE.finditer(data))
    if not cnt:
        return None
    (addr, n), *rest = cnt.most_common(2)
    if n < 5 or (rest and rest[0][1] * 2 > n):
        return None
    return {"addr": addr, "count": n,
            "evidence": [f"callnative {addr:#010x} followed by inline side=0 slot=6 in {n} places "
                         f"(next most common: {rest[0][1] if rest else 0})"]}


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
        if not _in_rom(rom, ptr - 1, 0x40):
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


def find_std(rom: RomImage) -> dict | None:
    t = find_std_scripts(rom)
    return None if t is None else dict(t, addr=int(t["addr"], 0))


def _in_rom(rom: RomImage, p: int, n: int = 1) -> bool:
    return ROM_BASE <= p and p + n <= ROM_BASE + len(rom)


def _s16(v: int) -> int:
    return v - 0x10000 if v & 0x8000 else v


class Scanner:
    def __init__(self, ctx):
        self.ctx = ctx
        self.rom = ctx.rom
        self.cmds = load_cmds()
        rt = ctx.profile.rom_tables
        std = rt.get("std_scripts")
        self.std = _addr(std["addr"]) if std else None
        cm = rt.get("createmon_native")
        cm_addr = _addr(cm["addr"]) if cm else None
        self.native_extra = {cm_addr: createmon_extra_len} if cm_addr else {}
        self.createmon = cm_addr
        on = rt.get("object_item_native")
        self.obj_item_native = _addr(on["addr"]) if on else None
        self.item_bound = on.get("item_bound") if on else None
        self.trainers = {t["id"]: t for t in ctx.data.get("trainers", [])}
        self.tm = tm_moves(ctx.rom, ctx.tables) if "items" in rt else {}
        self.events: list[dict] = []
        self.trainer_maps: dict[int, list[str]] = {}
        self.unknown_ops: dict[int, list] = {}      # op -> [addrs set, example (map, addr)]
        self.native_calls: dict[int, list] = {}
        self.suspect: dict[int, list] = {}          # native -> [places set, example (map, addr)]
        self.bad_ptrs: list[tuple[str, int, str]] = []
        self.errors: list[tuple[str, str]] = []
        self.unresolved: Counter = Counter()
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
        ev.update(fields)
        self.events.append(ev)

    def _bad(self, m, what: str, ptr: int) -> None:
        self.bad_ptrs.append((f"{m.group}.{m.num}", ptr, what))

    # -- scripts ------------------------------------------------------------------------
    def _walk(self, m, entry: int):
        res = walk(self.rom, entry, self.cmds, self.std, self.native_extra or None)
        mapid = f"{m.group}.{m.num}"
        for addr, op in res.unknown:
            self.unknown_ops.setdefault(op, [set(), (mapid, addr)])[0].add(addr)
        for c in res.natives:
            if c.name in ("callnative", "gotonative") and c.args[0] not in (self.createmon, self.obj_item_native):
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
                    or c.args[0] in (self.createmon, self.obj_item_native):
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

    def _var_value(self, by_addr: dict[int, Cmd], cmd: Cmd, var: int, arg_idx: int = 1) -> int | None:
        """Value last put into `var` in the LOOKBACK bytes before `cmd` (setvar/setorcopyvar)."""
        for off in range(1, LOOKBACK):
            c = by_addr.get(cmd.addr - off)
            if c is not None and c.name in ("setvar", "setorcopyvar") and c.args[0] == var \
                    and c.addr + c.length <= cmd.addr:
                return c.args[1]
        return None

    def _mon_arg(self, by_addr, cmd, v: int):
        if v >= 0x4000:
            r = self._var_value(by_addr, cmd, v)
            return r if r is not None and r < 0x4000 else None
        return v

    def _scan_script(self, m, origin: dict, entry: int) -> None:
        res = self._walk(m, entry)
        by_addr = {c.addr: c for c in res.cmds}
        mapid = f"{m.group}.{m.num}"
        blocked = self._blocked(mapid, res, by_addr)
        for c in res.cmds:
            n = c.name
            if c.addr in blocked:
                continue
            if n == "trainerbattle":
                ids = [c.args[1], c.args[3]] if c.args[0] == 13 else [c.args[1]]
                for tid in ids:
                    t = self.trainers.get(tid)
                    if t is None:
                        self.unresolved["trainerbattle id not in trainer table"] += 1
                        continue
                    lst = self.trainer_maps.setdefault(tid, [])
                    if mapid not in lst:
                        lst.append(mapid)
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
                if item >= 0x4000 or qty >= 0x4000:
                    item = self._var_value(by_addr, s0, item) if item >= 0x4000 else item
                    qty = self._var_value(by_addr, s0, qty) if qty >= 0x4000 else qty
                    if item is None or qty is None:
                        bad = s0.args[1] if item is None else s1.args[1]
                        self.unresolved[f"item/quantity given through unresolved var {bad:#06x}"] += 1
                        continue
                if c.args[0] == STD_FIND_ITEM and origin["source"] == "object":
                    self._emit(m, origin, "item_ball", (c.addr,), flag=origin.get("flag"),
                               **self._item(item, qty))
                else:
                    f = {"flag": self._after_flag(by_addr, c)}
                    if f["flag"] is None:
                        f = {}
                    self._emit(m, origin, "gift_item", (c.addr,), **self._item(item, qty), **f)
            elif n == "pokemart":
                items = self._mart(m, c.args[0])
                if items is not None:
                    self._emit(m, origin, "shop", (c.addr,), items=[self._item(i) for i in items])
            elif n == "callnative" and c.args[0] == self.createmon:
                self._createmon(m, origin, by_addr, c)
            elif n == "setwildbattle":
                sp, lv, it = c.args[0], c.args[1], c.args[2]
                f = {"item": it, "item_name": self._name("item", it)} if it else {}
                self._emit(m, origin, "static_mon", (c.addr,), species=sp,
                           species_name=self._name("species", sp), level=lv, **f)
            elif n == "setflag" and c.args[0] in BADGE_FLAGS:
                self._emit(m, origin, "badge", (c.args[0],), badge=BADGE_FLAGS[c.args[0]],
                           flag=c.args[0])

    def _mart(self, m, ptr: int) -> list[int] | None:
        if not _in_rom(self.rom, ptr, 2):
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

    def _createmon(self, m, origin, by_addr, c: Cmd) -> None:
        d = c.addr + 5
        side, slot = self.rom.u8(d), self.rom.u8(d + 1)
        sp = self._mon_arg(by_addr, c, self.rom.u16(d + 2))
        lv = self._mon_arg(by_addr, c, self.rom.u16(d + 4))
        flags = self.rom.u32(d + 6)
        if sp is None or lv is None:
            bad = self.rom.u16(d + 2) if sp is None else self.rom.u16(d + 4)
            self.unresolved[f"createmon species/level through unresolved var {bad:#06x}"] += 1
            return
        f = {}
        if flags & 1:
            item = self.rom.u16(d + 10)
            f = {"item": item, "item_name": self._name("item", item)}
        kind = "gift_mon" if side == 0 else "static_mon"
        self._emit(m, origin, kind, (c.addr,), species=sp, species_name=self._name("species", sp),
                   level=lv, **f)

    # -- map ----------------------------------------------------------------------------
    def _origin(self, n: int, source: str, script: int, **kw) -> dict:
        return {"id": (source, n), "source": source, "script": script, **kw}

    def scan_map(self, m) -> None:
        rom = self.rom
        if m.events_ptr:
            if not _in_rom(rom, m.events_ptr, 20):
                self._bad(m, "events pointer", m.events_ptr)
            else:
                self._scan_events(m)
        if m.scripts_ptr:
            if not _in_rom(rom, m.scripts_ptr, 1):
                self._bad(m, "map scripts pointer", m.scripts_ptr)
            else:
                self._scan_map_scripts(m)

    def _array(self, m, ptr: int, count: int, size: int, what: str) -> bool:
        if count and not _in_rom(self.rom, ptr, count * size):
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
                    item, hid = r.u16(a + BG_UNION), r.u16(a + BG_UNION + 2)
                    org = self._origin(i, "bg", 0, x=x, y=y)
                    self._emit(m, org, "hidden_item", (i,), hidden_item_id=hid,
                               flag=FLAG_HIDDEN_ITEMS_START + hid, **self._item(item))
                elif kind != BG_SECRET_BASE:
                    self.unresolved[f"bg event kind {kind}"] += 1

    def _scan_map_scripts(self, m) -> None:
        r = self.rom
        p = m.scripts_ptr
        for i in range(MS_MAX):
            if not _in_rom(r, p + 5 * i, 5):
                self._bad(m, "map script table", p + 5 * i)
                return
            ty, ptr = r.u8(p + 5 * i), r.u32(p + 5 * i + 1)
            if ty == 0:
                return
            if ty in MS_TABLE_TYPES:
                for j in range(TABLE_MAX):
                    if not _in_rom(r, ptr + 8 * j, 8):
                        self._bad(m, "map script (var, value, script) table", ptr + 8 * j)
                        break
                    var, _val, sc = r.u16(ptr + 8 * j), r.u16(ptr + 8 * j + 2), r.u32(ptr + 8 * j + 4)
                    if var == 0:
                        break
                    self._entry(m, self._origin(i * 100 + j, "map_script", sc, script_type=ty), sc)
            else:
                self._entry(m, self._origin(i, "map_script", ptr, script_type=ty), ptr)

    def _entry(self, m, origin: dict, script: int) -> None:
        if not _in_rom(self.rom, script):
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
    for t in ctx.data.get("trainers", []):
        t["maps"] = sc.trainer_maps.get(t["id"], [])
    ctx.data["script_events"] = sc.events
    ctx.data["_scan"] = sc
    return sc.events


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
    for what, n in sorted(sc.unresolved.items()):
        r.undecoded("script value", 0, f"{what}: {n}")
    for mapid, err in sc.errors:
        r.check(f"scan map {mapid}", False, err)
    r.check("map scan covered every map", not sc.errors, f"{len(sc.errors)} maps failed")
