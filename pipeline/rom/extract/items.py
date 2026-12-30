"""Items: TM/HM moves, the ItemInfo struct fields, and where each item can be obtained (`items.json`).

Seaglass `ItemInfo` is an 84-byte struct, but `rom_tables["items"]` is anchored on the NAME field,
so `entry` below is the item's name address. The struct starts 0x14 before the name:
  -0x14 u32 price, -0x10 u16 secondaryId, ... name[44] @0 (the anchor), +45 u8 pocket ...
  secondaryId, for TM/HM items, is the move id (Tm01 = item 582; ITEM_HM01 is 682).
  pocket @ name+45 (3 = TM/HM; 1 items, 2 balls, 4 berries, 5 key items), after the 44-byte name,
  so it lies inside the item's own struct. Unassigned TM slots carry 0 and are not in `tm_moves`.
Reading the move at name+0x44 (the old offset) lands in the NEXT item's struct (its secondaryId is
at name+0x54-0x10 = +0x44) and shifts every TM/HM by one item (D-084).

The other fields are found by anchor items in `find_item_fields` and stored name-relative in
`profile.rom_tables["items"]["fields"]` (no addresses are hard-coded). On Seaglass 3.0 they are:
  field-use function ptr -0x0c, description ptr -0x08, holdEffect u8 +0x2a (inside the 44-byte name field, after
  its padding), holdEffectParam +0x2b, importance +0x2c, pocket +0x2d, field-use type +0x2e,
  battleUsage +0x2f, flingPower +0x30. The u8 at +0x3c is a price tier, not a hold effect.
"""
from __future__ import annotations

import re

from pipeline.rom.hold_effects import HOLD_EFFECT_IDS, hold_effect_name, hold_effect_names
from pipeline.rom.tables import POCKET_NAMES, _addr
from pipeline.world.rom_image import ROM_BASE

ITEM_POCKET_OFF = 45                # PRIOR (D-084); the anchored `fields["pocket"]` wins when extract found it
ITEM_NAME_ANCHOR_TO_STRUCT = 0x14   # the ItemInfo struct starts this far before the name
ITEM_MOVE_OFF = 4 - ITEM_NAME_ANCHOR_TO_STRUCT   # secondaryId u16 @ struct+4 = name-0x10
POCKET_TM_HM = 3
STRUCT_SIZE = 0x54


def _items(tables) -> tuple[int, int, int]:
    t = tables.profile.rom_tables["items"]
    return _addr(t["addr"]), int(t["stride"]), int(t.get("count", 0))


def pocket_off(tables) -> int | None:
    """The pocket byte's name-relative offset: anchored by `find_item_fields` when known, else the D-084 prior.
    Vanilla: the layout's struct offset (its table address is the struct start, the name is at +0). A from-layout
    engine (1.15.2 on) reads pockets with `tables.item(i).pocket`: None (unread) unless extract anchored the field,
    never the 1.9.3 prior."""
    if getattr(tables, "vanilla", False):
        return tables._L["item"]["pocket"]
    if getattr(tables, "from_layout", False):
        return (tables.profile.rom_tables["items"].get("fields") or {}).get("pocket")
    return int((tables.profile.rom_tables["items"].get("fields") or {}).get("pocket", ITEM_POCKET_OFF))


def is_tm(rom, tables, item_id: int) -> bool:
    """True when `item_id` is in the TM/HM pocket (even if it has no move assigned)."""
    addr, stride, count = _items(tables)
    if item_id < 0 or (count and item_id >= count):
        return False
    if getattr(tables, "from_layout", False):       # the pocket as RomTables reads it, TM/HM's number from the layout
        return tables.item(item_id).pocket == tables._L["item"]["pockets"]["POCKET_TM_HM"]
    return rom.u8(addr + item_id * stride + pocket_off(tables)) == POCKET_TM_HM


def tm_moves(rom, tables) -> dict[int, int]:
    """TM/HM item id -> move id, for every TM/HM-pocket item with a move assigned.
    Vanilla: the TM/HM items in id order (TM01..TM50, HM01..HM08) teach sTMHMMoves[k] (pret party_menu.c
    ItemIdToBattleMoveId); {} when the profile has no tmhm_moves table."""
    if getattr(tables, "vanilla", False):
        if "tmhm_moves" not in tables.profile.rom_tables:
            return {}
        maddr, mstride, mcount = tables._t("tmhm_moves")
        tms = [i for i in range(_items(tables)[2]) if is_tm(rom, tables, i)]
        return {i: rom.u16(maddr + k * mstride) for k, i in enumerate(tms[:mcount])}
    if getattr(tables, "from_layout", False):     # 1.15.2 on: gTMHMItemMoveIds {item, move}, entry 0 the failsafe
        if "tm_moves" not in tables.profile.rom_tables:
            return {}
        T, (taddr, tstride, tcount) = tables._L["tm_moves"], tables._t("tm_moves")
        return {rom.u16(e + T["item"]): rom.u16(e + T["move"]) for e in (taddr + k * tstride for k in range(1, tcount))}
    addr, stride, count = _items(tables)
    poff = pocket_off(tables)
    out: dict[int, int] = {}
    for i in range(count):
        a = addr + i * stride
        if rom.u8(a + poff) == POCKET_TM_HM:
            move = rom.u16(a + ITEM_MOVE_OFF)
            if move:
                out[i] = move
    return out


# -- struct fields found by anchors --------------------------------------------------------

_BALL, _ITEMS, _TM, _BERRY, _KEY = 2, 1, 3, 4, 5
_HE = HOLD_EFFECT_IDS
WIDE = ("price", "field_use_func")          # u32 fields; every other attribute is a u8


def _is_ptr(v: int) -> bool:
    return ROM_BASE <= v < ROM_BASE + 0x02000000


def _eq(x):
    return lambda v: v == x


# attribute -> {anchor item name: predicate(value)}; the field is the lowest name-relative offset
# where every predicate holds.
ANCHORS: dict[str, dict] = {
    "price": {"Poké Ball": _eq(200), "Great Ball": _eq(600), "Master Ball": _eq(0)},
    "field_use_func": {"Potion": _is_ptr, "Leftovers": _is_ptr, "Poké Ball": _eq(0)},
    "hold_effect": {"Leftovers": _eq(_HE["LEFTOVERS"]), "Choice Band": _eq(_HE["CHOICE_BAND"]),
                    "Oran Berry": _eq(_HE["RESTORE_HP"]), "Potion": _eq(0)},
    "hold_param": {"Leftovers": _eq(10), "Quick Claw": _eq(20), "Sitrus Berry": _eq(25)},
    "importance": {"Bicycle": lambda v: v != 0, "Old Rod": lambda v: v != 0,
                   "Potion": _eq(0), "Poké Ball": _eq(0), "Leftovers": _eq(0)},
    "pocket": {"Poké Ball": _eq(_BALL), "Net Ball": _eq(_BALL), "Potion": _eq(_ITEMS),
               "Tm01": _eq(_TM), "Oran Berry": _eq(_BERRY), "Bicycle": _eq(_KEY)},
    "field_use": {"Potion": _eq(1), "Escape Rope": _eq(2), "Heart Scale": _eq(4)},
    "fling_power": {"Quick Claw": _eq(80), "Macho Brace": _eq(60), "Oran Berry": _eq(10)},
}
FIELD_ATTRS = [*ANCHORS, "battle_usage"]


def read_item_fields(rom, name_addr: int, fields: dict | None) -> dict:
    """Struct fields of the item whose name is at `name_addr`. Only attributes in `fields`
    (name-relative offsets from `find_item_fields`) are read; pocket falls back to its D-084 offset."""
    f = dict(fields or {})
    f.setdefault("pocket", ITEM_POCKET_OFF)
    out = {}
    for attr, off in f.items():
        if attr in FIELD_ATTRS:
            a = name_addr + int(off)
            out[attr] = rom.u32(a) if attr in WIDE else rom.u8(a)
    return out


def find_item_fields(rom, tables) -> tuple[dict[str, int], list[str], list[str]]:
    """Name-relative offsets of the ItemInfo fields, by anchor items (D-084 style).

    Returns (offsets, evidence lines, problems). An attribute whose anchors match no offset is
    missing from `offsets` and named in `problems`."""
    addr, stride, _ = _items(tables)
    lo = -ITEM_NAME_ANCHOR_TO_STRUCT
    hi = STRUCT_SIZE + lo

    def read(i, off, width):
        a = addr + i * stride + off
        return rom.u32(a) if width == 4 else rom.u8(a)

    def iid(*names):
        for n in names:
            i = tables.item_id(n)
            if i is not None:
                return i
        return None

    offsets: dict[str, int] = {}
    evidence: list[str] = []
    problems: list[str] = []
    for attr, anchors in ANCHORS.items():
        width = 4 if attr in WIDE else 1
        ids = {n: iid(n) for n in anchors}
        absent = [n for n, i in ids.items() if i is None]
        if absent:
            problems.append(f"{attr}: anchor item(s) {absent} not in the table")
            continue
        for off in range(lo, hi - width + 1):
            if all(pred(read(ids[n], off, width)) for n, pred in anchors.items()):
                offsets[attr] = off
                evidence.append(f"{attr} @{off:+#x}: anchors {', '.join(anchors)}")
                break
        else:
            problems.append(f"{attr}: no offset satisfies the anchors {', '.join(anchors)}")
    # battleUsage: X Attack and X Defense agree and are non-zero, Dire Hit differs, held/trinket items 0.
    xa, xd, dh = iid("X Attack"), iid("X Defend", "X Defense"), iid("Dire Hit")
    zero = [iid("Leftovers"), iid("Heart Scale")]
    if None in (xa, xd, dh, *zero):
        problems.append("battle_usage: anchor items missing")
    else:
        for off in range(lo, hi):
            if off in offsets.values():
                continue
            a, d, h = (read(i, off, 1) for i in (xa, xd, dh))
            if a and a == d and h and h != a and all(read(z, off, 1) == 0 for z in zero):
                offsets["battle_usage"] = off
                evidence.append(f"battle_usage @{off:+#x}: X Attack == X Defense non-zero, Dire Hit differs, "
                                "Leftovers and Heart Scale 0")
                break
        else:
            problems.append("battle_usage: no offset satisfies the X Attack / X Defense anchor")
    return offsets, evidence, problems


# -- Exp. Share --------------------------------------------------------------------------

def _r0_calls(rom, start: int, limit: int = 0x80) -> list[tuple[int | None, int]]:
    """(r0 constant, target) for each Thumb BL from ``start`` to the first ``bx`` / ``pop {pc}``: r0 is the constant
    the instructions just before the BL build (``movs r0, #imm`` or ``ldr r0, [pc, #]``, then ``lsls r0, r0, #n`` or
    ``adds r0, #imm``, with a ``push`` between kept), else None."""
    out, a, r0 = [], start & ~1, None
    for _ in range(limit // 2):
        h = rom.u16(a)
        if h >> 11 == 0b11110:                                  # BL: two halfwords, 22-bit signed offset
            off = ((h & 0x7FF) << 12) | ((rom.u16(a + 2) & 0x7FF) << 1)
            out.append((r0, a + 4 + off - (0x800000 if off & 0x400000 else 0)))
            r0, a = None, a + 4
            continue
        if h & 0xFF87 == 0x4700 or h >> 8 == 0xBD:              # bx rN / pop {.., pc}: the function returns
            break
        if h >> 9 == 0b1011010:                                  # push {..}: r0 unchanged
            a += 2
            continue
        if r0 is not None and h & 0xF83F == 0 and h:            # lsls r0, r0, #n (GCC builds 0x880 as 0x88 << 4)
            r0 = r0 << (h >> 6 & 31) & 0xFFFFFFFF
        elif r0 is not None and h >> 8 == 0x30:                 # adds r0, #imm
            r0 += h & 0xFF
        else:
            r0 = h & 0xFF if h >> 8 == 0x20 else rom.u32(((a + 4) & ~3) + (h & 0xFF) * 4) if h >> 8 == 0x48 else None
        a += 2
    return out


def find_exp_share(rom, tables) -> dict:
    """``profile.mechanics["exp_share"]``: kind none (no such item), held (not a key item: the old held Exp. Share) or
    party (expansion I_EXP_SHARE_ITEM >= GEN_6, a key item toggled from the bag). For party the flag is read from the
    item's field-use function (item_use.c ItemUseOutOfBattle_ExpShare): its first call is IsGen6ExpShareEnabled,
    whose body is FlagGet(I_EXP_SHARE_FLAG); the same constant must be loaded again for a later call (FlagToggle).
    ``flag`` is None when that does not decode."""
    iid = tables.item_id("Exp. Share")
    if iid is None:
        return {"kind": "none", "evidence": ["no item named Exp. Share in the item table"]}
    it, pockets = tables.item(iid), getattr(tables, "pocket_names", POCKET_NAMES)
    key = tables._L["item"]["pockets"]["POCKET_KEY_ITEMS"] if getattr(tables, "from_layout", False) else _KEY
    if it.pocket != key:            # by the engine's enum, not by name
        return {"kind": "held", "item": iid, "flag": None,
                "evidence": [f"Exp. Share (item {iid}) is in pocket {pockets.get(it.pocket, it.pocket)}, not "
                             "Key Items: a held item"]}
    out = {"kind": "party", "item": iid, "flag": None}
    fn = it.field_use_func
    calls = _r0_calls(rom, fn) if _is_ptr(fn) else []
    inner = _r0_calls(rom, calls[0][1]) if calls and _is_ptr(calls[0][1]) else []
    flag = inner[0][0] if len(inner) == 1 else None
    toggle = next((t for r0, t in calls[1:] if flag is not None and r0 == flag and t != inner[0][1]), None)
    if flag is None or toggle is None:
        out["evidence"] = [f"Exp. Share (item {iid}) is a key item; its field-use function {fn:#010x} did not decode "
                           "to FlagGet / FlagToggle of one constant: the flag is unknown"]
        return out
    out["flag"] = flag
    out["evidence"] = [f"Exp. Share (item {iid}) is a key item; field-use function {fn:#010x} calls {calls[0][1]:#010x} "
                       f"(IsGen6ExpShareEnabled = FlagGet({flag:#x}) via {inner[0][1]:#010x}) and later "
                       f"{toggle:#010x}({flag:#x}) (FlagToggle): I_EXP_SHARE_FLAG = {flag:#x}"]
    return out


# -- field poison ------------------------------------------------------------------------

# data/scripts/field_poison.inc EventScript_FieldPoison: lockall; special TryFieldPoisonWhiteOut; waitstate;
# goto_if_eq VAR_RESULT, x, ptr (twice); releaseall; end
_FIELD_POISON_SCRIPT = re.compile(rb"\x69\x25..\x27\x21\x0d\x80..\x06\x01...\x08\x21\x0d\x80..\x06\x01...\x08\x6b\x02", re.S)


def find_field_poison(rom) -> dict:
    """``profile.mechanics["field_poison"]``: does walking hurt a poisoned Pokémon? Only the step code
    (field_control_avatar.c, compiled when expansion OW_POISON_DAMAGE < GEN_5) loads EventScript_FieldPoison, so a
    code literal holding the script's address means steps hurt (1 HP every 4 steps; faint at 0 in Gen 3, 1 HP left in
    Gen 4: not told apart here); no literal means none. kind: none, steps or unknown (script not found)."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    hits = [m.start() for m in _FIELD_POISON_SCRIPT.finditer(data)]
    if len(hits) != 1:
        return {"kind": "unknown", "evidence": [f"EventScript_FieldPoison matched {len(hits)} times, not once"]}
    addr = ROM_BASE + hits[0]
    word, i, refs = addr.to_bytes(4, "little"), data.find(addr.to_bytes(4, "little")), []
    while i != -1:
        if i % 4 == 0:
            refs.append(ROM_BASE + i)
        i = data.find(word, i + 1)
    if refs:
        return {"kind": "steps", "evidence": [f"EventScript_FieldPoison at {addr:#010x} is loaded from {refs[0]:#010x}: "
                                              "the step code is compiled (OW_POISON_DAMAGE < GEN_5)"]}
    return {"kind": "none", "evidence": [f"EventScript_FieldPoison at {addr:#010x} is never loaded by code: "
                                         "OW_POISON_DAMAGE >= GEN_5, no field poison damage"]}


# -- sources -----------------------------------------------------------------------------

SOURCE_TYPES = ("shop", "item_ball", "hidden_item", "gift_item", "obstacle_item")


def map_areas(areas) -> dict[str, tuple[str, int | None]]:
    """`"group.num"` -> (area id, first segment) from areas.json (interiors are listed in `maps`)."""
    rows = areas["areas"] if isinstance(areas, dict) else areas
    out: dict[str, tuple[str, int | None]] = {}
    for a in rows:
        for m in a.get("maps", []):
            out.setdefault(m, (a["id"], a.get("first_segment")))
    return out


def build_sources(events: list[dict], areas) -> dict[int, list[dict]]:
    """item id -> [{type, map, map_name, area_id, x, y, segment, flag?, quantity?, badges_needed?}] from
    script events. A map outside every area gets area_id and segment None. `badges_needed`: the fewest badges a shop with
    stock by badge count (`badges`) sells it at, when not 0."""
    where = map_areas(areas) if areas else {}
    out: dict[int, list[dict]] = {}
    for e in events:
        if e.get("forbidden") or e["type"] not in SOURCE_TYPES:
            continue
        items = [x["item"] for x in e["items"]] if e["type"] == "shop" else [e["item"]]
        area_id, seg = where.get(e["map"], (None, None))
        for item in items:
            src = {"type": e["type"], "map": e["map"], "map_name": e["map_name"], "area_id": area_id,
                   "x": e.get("x"), "y": e.get("y"), "segment": seg}
            if e["type"] != "shop" and e.get("flag") is not None:
                src["flag"] = e["flag"]
            if e["type"] in ("item_ball", "gift_item") and e.get("quantity", 1) != 1:
                src["quantity"] = e["quantity"]
            if e["type"] == "obstacle_item":
                src["obstacle"] = e["obstacle"]
                if e.get("choice"):
                    src["one_of_several"] = True
            lst = out.setdefault(item, [])
            need = e.get("badges", 0)
            old = next((x for x in lst if {k: v for k, v in x.items() if k != "badges_needed"} == src), None)
            if old is None:
                lst.append({**src, **({"badges_needed": need} if need else {})})
            elif need < old.get("badges_needed", 0):
                old.pop("badges_needed")
                old.update({"badges_needed": need} if need else {})
    return out


# -- effects -----------------------------------------------------------------------------
#
# This ROM (expansion 1.9.x item rework) has NO per-item effect byte array: the struct's pointer at
# -0x0c is the field-use function (shared by every medicine; Potion and Antidote hold the same one).
# What the struct does say, per item:
#   battleUsage  = EFFECT_ITEM_* (1 restore HP, 2 cure status, 3 heal+cure, 4 raise stat, 5 guard spec,
#                  6 dire hit, 7 escape, 8 ball, 9 revive, 10 restore PP, 11 all stats +1)
#   holdEffectParam = the amount (HP 20/60/..., 255 = full; PP; X-item stages)
#   fieldUse     = 5 for "pick a move" (Ether), 1 for party-only
# Which status a cure heals, whether a revive is half or full, and which stat an X item raises are not
# in any struct field; they are read from the item's own description text, but only for items whose
# battleUsage confirms the category. Anything else decodes to {} (never guessed).
# `effect_source` records where each key came from.
# The EFFECT_ITEM_* / ITEM_USE_* numbers are 1.15.2's too (tests/test_item_effects.py checks the headers).

_STAT_RE = r"(Sp\. ?Atk|Sp\. ?Def|Attack|Defense|Speed|HP)"
_STATUS_ORDER = ("poison", "burn", "freeze", "sleep", "paralysis", "confusion", "infatuation")
_STATUS_ALL = ("poison", "burn", "freeze", "sleep", "paralysis", "confusion")
_CURE_WORDS = (("poison", r"poison"), ("burn", r"\bburn"), ("freeze", r"defrost|frozen|freez"),
               ("sleep", r"awaken|sleep"), ("paralysis", r"paraly"), ("confusion", r"confus"),
               ("infatuation", r"attraction|infatuat"))


def _stat_key(txt: str) -> str | None:
    t = re.sub(r"[ .]", "", txt).lower()
    return {"spatk": "spa", "spdef": "spd", "attack": "atk", "defense": "def", "speed": "spe", "hp": "hp"}.get(t)


def _cures(desc: str) -> list[str]:
    if re.search(r"all (the )?status|any status|status problems", desc, re.I):
        return list(_STATUS_ALL)
    return [k for k, pat in _CURE_WORDS if re.search(pat, desc, re.I)]


def decode_effect(e: dict, gen: int) -> tuple[dict, dict]:
    """(effect, effect_source) for an items.json-style entry (needs name, description, battle_usage,
    hold_param, hold_effect_name, field_use). See the block comment above for the evidence used."""
    desc = " ".join((e.get("description") or "").split())
    bu, param = e.get("battle_usage") or 0, e.get("hold_param") or 0
    he = e.get("hold_effect_name") or "NONE"
    held = he not in ("NONE", "RESTORE_HP", "RESTORE_PCT_HP")
    out: dict = {}
    src: dict = {}

    def put(key, val, how):
        out[key], src[key] = val, how

    if bu in (1, 3):                                           # restore HP (3: and cure status)
        m = re.search(r"by (\d+) points|restores (\d+) HP", desc, re.I)
        if he == "RESTORE_PCT_HP" and param:
            put("heal_percent", param, "battle_usage+hold_param")
        elif param == 255 or (not param and re.search(r"fully restores the HP", desc, re.I)):
            put("heal_full", True, "battle_usage+hold_param" if param else "battle_usage+description")
        elif param:
            put("heal_hp", param, "battle_usage+hold_param")
        elif m:
            put("heal_hp", int(m.group(1) or m.group(2)), "battle_usage+description")
        if bu == 3 and out:
            put("cure", list(_STATUS_ALL), "battle_usage+description")
    elif bu == 2:
        c = _cures(desc)
        if c:
            put("cure", [k for k in _STATUS_ORDER if k in c], "battle_usage+description")
    elif bu == 9:
        if re.search(r"\bhalf\b", desc, re.I):
            put("revive", "half", "battle_usage+description")
        elif re.search(r"\ball its HP|full HP", desc, re.I):
            put("revive", "full", "battle_usage+description")
    elif bu == 10 and param:
        put("pp", {"amount": "full" if param == 255 else param, "all_moves": e.get("field_use") != 5},
            "battle_usage+hold_param+field_use")
    elif bu == 4 and param:
        stage = param if gen >= 7 else 1                       # X items were +1 before Gen 7, +2 from Gen 7
        m = re.search(r"stat " + _STAT_RE, desc, re.I)
        if m and _stat_key(m.group(1)):
            put("stat_stage", {_stat_key(m.group(1)): stage}, "battle_usage+hold_param+description+gen")
        elif re.search(r"accuracy", desc, re.I):
            put("stat_stage", {"acc": stage}, "battle_usage+hold_param+description+gen")
    elif bu == 6:
        put("stat_stage", {"crit": 2}, "battle_usage+gen")     # Dire Hit = Focus Energy, +2 crit stages
    elif bu == 11 and re.search(r"every stat", desc, re.I) and re.search(r"one stage", desc, re.I):
        put("stat_stage", {k: 1 for k in ("atk", "def", "spa", "spd", "spe")}, "battle_usage+description")
    elif bu == 0 and not held:
        if re.search(r"raises the level of a pok.mon by one", desc, re.I):
            put("level_up", True, "description")
        elif re.search(r"\bevolves?\b", desc, re.I) and not re.search(r"\bmega\s+evolv", desc, re.I):   # Mega Ring
            put("evolution", True, "description")
        else:
            m = re.match(r"(An item that r|R)aises the base " + _STAT_RE, desc)
            if m and _stat_key(m.group(2)):
                put("ev", {_stat_key(m.group(2)): 1 if m.group(1).startswith("An") else 10}, "description")
    return out, src


def _vanilla_item_checks(rep, data: dict) -> None:
    """Anchor checks on a vanilla items.json (pret src/data/items.h values); effects are not decoded on vanilla."""
    by_name = {v["name"]: v for v in data.values()}
    pb, po = by_name.get("POKé BALL", {}), by_name.get("POTION", {})
    rep.check("POKé BALL price 200 in the balls pocket", pb.get("price") == 200 and pb.get("pocket") == POCKET_NAMES[_BALL])
    rep.check("POTION price 300, hold_param 20", po.get("price") == 300 and po.get("hold_param") == 20)
    rep.check("LEFTOVERS hold effect LEFTOVERS", by_name.get("LEFTOVERS", {}).get("hold_effect_name") == "LEFTOVERS")
    rep.check("TM01 teaches FOCUS PUNCH, HM08 DIVE",
              by_name.get("TM01", {}).get("tm_move_name") == "FOCUS PUNCH"
              and by_name.get("HM08", {}).get("tm_move_name") == "DIVE")
    rep.table("items", {**rep.tables.get("items", {}), "items.json entries": len(data),
                        "with a source": sum(1 for v in data.values() if v["sources"]),
                        "struct": "vanilla struct Item, 44 bytes, offsets from layout_pokeemerald.json",
                        "effects decoded": "none: vanilla item effects live in gItemEffectTable (not read); "
                                           "effect is {} for every item",
                        "tm moves": "sTMHMMoves, the TM/HM pocket items in id order"})
    unknown = sorted({v["hold_effect"] for v in data.values() if (v["hold_effect_name"] or "").startswith("UNKNOWN_")})
    if unknown:
        rep.note(f"item hold-effect values {unknown} have no name in data/pokeemerald_hold_effects.json")


# -- items.json --------------------------------------------------------------------------

def item_entry(i: int, name: str, description: str, raw: dict, tm_move: tuple[int, str] | None,
               sources: list[dict], layout: str | dict | None = None, pockets: dict | None = None) -> dict:
    he = raw.get("hold_effect")
    ptr = raw.get("field_use_func")
    e = {
        "id": i, "name": name,
        "pocket": (pockets or POCKET_NAMES).get(raw.get("pocket", 0), str(raw.get("pocket", 0))),
        "price": raw.get("price"), "description": description,
        "hold_effect": he, "hold_effect_name": hold_effect_name(he, layout) if he is not None else None,
        "hold_param": raw.get("hold_param"), "battle_usage": raw.get("battle_usage"),
        "field_use": raw.get("field_use"), "importance": raw.get("importance"),
        "fling_power": raw.get("fling_power"),
    }
    if tm_move:
        e["tm_move"], e["tm_move_name"] = tm_move
    e["field_use_func"] = f"0x{ptr:08X}" if ptr and _is_ptr(ptr) else None
    e["sources"] = sources
    return e


def decode_items(ctx, fields: dict[str, int], sources: dict[int, list[dict]]) -> dict:
    rom, t = ctx.rom, ctx.tables
    addr, stride, count = _items(t)
    tms = tm_moves(rom, t)
    out: dict = {}
    gen = int((getattr(ctx.profile, "mechanics", None) or {}).get("gen", 9))
    vanilla, layout = getattr(t, "vanilla", False), getattr(t, "from_layout", False)
    he_names = "vanilla" if vanilla else hold_effect_names(ctx.profile) if layout else None
    for i in range(1, count):
        it = t.item(i)
        if not it.name:
            continue                                     # blank name = unused id
        if vanilla or layout:                            # layout offsets, read by RomTables (no fling power in Gen 3)
            raw = {k: getattr(it, k) for k in ("pocket", "price", "hold_effect", "hold_param", "battle_usage",
                                                "field_use", "importance", "field_use_func")
                   + (("fling_power",) if layout else ())}
        else:
            raw = read_item_fields(rom, addr + i * stride, fields)
        tm = (tms[i], t.move(tms[i]).name) if i in tms else None
        e = item_entry(i, it.name, it.description, raw, tm, sources.get(i, []), he_names,
                       getattr(t, "pocket_names", None))
        # vanilla battleUsage is ITEM_B_USE_MEDICINE/OTHER, not EFFECT_ITEM_*: the effect lives in gItemEffectTable,
        # not decoded yet, so effect stays {} rather than a guess from the expansion rules
        e["effect"], e["effect_source"] = ({}, {}) if vanilla else decode_effect(e, gen)
        out[str(i)] = e
    return out


def step_items(ctx) -> None:
    import json

    from pipeline.rom.extract.output import extracted_dir, write_json
    from pipeline.rom.profile import save_profile

    rep = ctx.report
    tab = ctx.profile.rom_tables["items"]
    vanilla, layout = getattr(ctx.tables, "vanilla", False), getattr(ctx.tables, "from_layout", False)
    if vanilla or layout:     # struct offsets from the layout file, read by RomTables.item: nothing to find
        fields, evidence = {}, [f"{'vanilla struct Item' if vanilla else 'ItemInfo'} ({ctx.tables._L['item']['size']} "
                                "bytes) at the layout offsets"]
    else:
        fields, evidence, problems = find_item_fields(ctx.rom, ctx.tables)
        for p in problems:
            rep.check(f"item field {p.split(':')[0]} found", False, p)
        if "price" not in fields:
            return
        tab["fields"] = fields
        tab["evidence"] = [e for e in tab.get("evidence", []) if not e.startswith("ItemInfo ")] + \
            [f"ItemInfo {e}" for e in evidence]
        ctx.tables._cache = {k: v for k, v in ctx.tables._cache.items() if k[0] != "items"}
    ctx.profile.mechanics["exp_share"] = exp = find_exp_share(ctx.rom, ctx.tables)
    rep.check("Exp. Share kind decoded (flag found for a key item)", exp["kind"] != "party" or exp["flag"] is not None,
              "; ".join(exp["evidence"]))
    ctx.profile.mechanics["field_poison"] = fp = find_field_poison(ctx.rom)
    rep.check("field poison decoded", fp["kind"] != "unknown", "; ".join(fp["evidence"]))
    save_profile(ctx.profile)
    areas = ctx.data.get("areas")
    if areas is None:
        path = extracted_dir(ctx.rom_id) / "areas.json"
        areas = json.loads(path.read_text()) if path.exists() else None
    events = ctx.data.get("script_events", [])
    data = decode_items(ctx, fields, build_sources(events, areas))
    ctx.data["items"] = data
    write_json(ctx.rom_id, "items", data)
    from pipeline.rom.extract.battle_facts import record_exp_candy
    ec = record_exp_candy(ctx.profile.mechanics, ctx.rom, data.values())
    if not vanilla:     # Gen 3 has no Exp. Candy
        rep.check("Exp. Candy exp table known (ROM, or a measured one kept)", bool(ec["values"]), "; ".join(ec["evidence"]))
    save_profile(ctx.profile)

    if vanilla:
        _vanilla_item_checks(rep, data)
        return
    by_name = {v["name"]: v for v in data.values()}
    pb = by_name.get("Poké Ball", {})
    if layout:      # the offsets are the layout's; a hack may reprice the Poké Ball
        rep.check("Poké Ball priced, in the balls pocket, Master Ball free",
                  bool(pb.get("price")) and pb.get("pocket") == POCKET_NAMES[_BALL]
                  and by_name.get("Master Ball", {}).get("price") == 0)
    else:
        rep.check("Poké Ball price 200 in the balls pocket",
                  pb.get("price") == 200 and pb.get("pocket") == POCKET_NAMES[_BALL])
    rep.check("Leftovers hold effect LEFTOVERS", by_name.get("Leftovers", {}).get("hold_effect_name") == "LEFTOVERS")
    rep.check("Choice Band hold effect CHOICE_BAND",
              by_name.get("Choice Band", {}).get("hold_effect_name") == "CHOICE_BAND")
    xa, xd = by_name.get("X Attack", {}), by_name.get("X Defense", {})
    rep.check("X Attack battle usage equals X Defense and is non-zero",
              bool(xa.get("battle_usage")) and xa.get("battle_usage") == xd.get("battle_usage"))
    shop_ids = {x["item"] for e in events if e["type"] == "shop" and not e.get("forbidden") for x in e["items"]}
    missing = sorted(i for i in shop_ids
                     if not any(s["type"] == "shop" for s in data.get(str(i), {}).get("sources", [])))
    rep.check("every shop item has a shop source", not missing, f"missing ids {missing}" if missing else "")
    unknown = sorted({v["hold_effect"] for v in data.values()
                      if (v["hold_effect_name"] or "").startswith("UNKNOWN_")})
    eff = {k: v["effect"] for k, v in by_name.items()}
    anchors = {
        "Potion heals 20 (hold_param, battle_usage 1)": eff.get("Potion") == {"heal_hp": 20},
        "Antidote cures poison only (battle_usage 2 + description)": eff.get("Antidote") == {"cure": ["poison"]},
        "Full Heal cures every status (battle_usage 2 + description)":
            set(eff.get("Full Heal", {}).get("cure", [])) >= {"poison", "burn", "freeze", "sleep", "paralysis"},
        "Revive is half, Max Revive full (battle_usage 9 + description)":
            eff.get("Revive") == {"revive": "half"} and eff.get("Max Revive") == {"revive": "full"},
        "X Attack raises Atk (battle_usage 4, hold_param 2, +2 in Gen 7+ else +1)":
            "atk" in eff.get("X Attack", {}).get("stat_stage", {}),
        "Rare Candy is level_up (description)": eff.get("Rare Candy") == {"level_up": True},
    }
    for label, ok in anchors.items():
        rep.check(f"item effect anchor: {label}", bool(ok))
    decoded = sum(1 for v in data.values() if v["effect"])
    rep.table("items", {
        **rep.tables.get("items", {}),
        "effects decoded": f"{decoded} of {len(data)} items have a non-empty effect; the rest are {{}} "
                           "(held items, balls, key items, anything the fields cannot decide)",
        "effect sources": "no per-item effect byte array exists in this ROM: the -0x0c pointer is the shared "
                          "field-use function. effect = battle_usage (EFFECT_ITEM_*) + hold_param (amounts, X-item "
                          "stages, 255 = full) + field_use (5 = pick a move) + the item's own description for "
                          "which status / half or full / which stat; each key's source is in effect_source",
        "effect anchors": ", ".join(anchors),
        "items.json entries": len(data),
        "with a source": sum(1 for v in data.values() if v["sources"]),
        "struct": "ItemInfo at the offsets of the engine's layout file (D-526)" if layout else
                  f"anchored on the name; the struct starts {ITEM_NAME_ANCHOR_TO_STRUCT:#x} before it, "
                  f"size {STRUCT_SIZE:#x} (D-084)",
        "field offsets (name-relative)": ", ".join(f"{k} {v:+#x}" for k, v in fields.items()),
        "hold effects without a name in hold_effects.py": unknown or "none",
        "evidence": evidence,
    })
    if unknown:
        rep.note(f"item hold-effect values {unknown} have no name in pipeline/rom/hold_effects.py")
