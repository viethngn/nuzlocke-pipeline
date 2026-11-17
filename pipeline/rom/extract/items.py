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
  effect ptr -0x0c, description ptr -0x08, holdEffect u8 +0x2a (inside the 44-byte name field, after
  its padding), holdEffectParam +0x2b, importance +0x2c, pocket +0x2d, field-use type +0x2e,
  battleUsage +0x2f, flingPower +0x30. The u8 at +0x3c is a price tier, not a hold effect.
"""
from __future__ import annotations

from pipeline.rom.hold_effects import HOLD_EFFECT_IDS, hold_effect_name
from pipeline.rom.tables import POCKET_NAMES, _addr
from pipeline.world.rom_image import ROM_BASE

ITEM_POCKET_OFF = 45
ITEM_NAME_ANCHOR_TO_STRUCT = 0x14   # the ItemInfo struct starts this far before the name
ITEM_MOVE_OFF = 4 - ITEM_NAME_ANCHOR_TO_STRUCT   # secondaryId u16 @ struct+4 = name-0x10
POCKET_TM_HM = 3
STRUCT_SIZE = 0x54


def _items(tables) -> tuple[int, int, int]:
    t = tables.profile.rom_tables["items"]
    return _addr(t["addr"]), int(t["stride"]), int(t.get("count", 0))


def is_tm(rom, tables, item_id: int) -> bool:
    """True when `item_id` is in the TM/HM pocket (even if it has no move assigned)."""
    addr, stride, count = _items(tables)
    if item_id < 0 or (count and item_id >= count):
        return False
    return rom.u8(addr + item_id * stride + ITEM_POCKET_OFF) == POCKET_TM_HM


def tm_moves(rom, tables) -> dict[int, int]:
    """TM/HM item id -> move id, for every TM/HM-pocket item with a move assigned."""
    addr, stride, count = _items(tables)
    out: dict[int, int] = {}
    for i in range(count):
        a = addr + i * stride
        if rom.u8(a + ITEM_POCKET_OFF) == POCKET_TM_HM:
            move = rom.u16(a + ITEM_MOVE_OFF)
            if move:
                out[i] = move
    return out


# -- struct fields found by anchors --------------------------------------------------------

_BALL, _ITEMS, _TM, _BERRY, _KEY = 2, 1, 3, 4, 5
_HE = HOLD_EFFECT_IDS
WIDE = ("price", "effect_ptr")          # u32 fields; every other attribute is a u8


def _is_ptr(v: int) -> bool:
    return ROM_BASE <= v < ROM_BASE + 0x02000000


def _eq(x):
    return lambda v: v == x


# attribute -> {anchor item name: predicate(value)}; the field is the lowest name-relative offset
# where every predicate holds.
ANCHORS: dict[str, dict] = {
    "price": {"Poké Ball": _eq(200), "Great Ball": _eq(600), "Master Ball": _eq(0)},
    "effect_ptr": {"Potion": _is_ptr, "Leftovers": _is_ptr, "Poké Ball": _eq(0)},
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


# -- sources -----------------------------------------------------------------------------

SOURCE_TYPES = ("shop", "item_ball", "hidden_item", "gift_item")


def map_areas(areas) -> dict[str, tuple[str, int | None]]:
    """`"group.num"` -> (area id, first segment) from areas.json (interiors are listed in `maps`)."""
    rows = areas["areas"] if isinstance(areas, dict) else areas
    out: dict[str, tuple[str, int | None]] = {}
    for a in rows:
        for m in a.get("maps", []):
            out.setdefault(m, (a["id"], a.get("first_segment")))
    return out


def build_sources(events: list[dict], areas) -> dict[int, list[dict]]:
    """item id -> [{type, map, map_name, area_id, x, y, segment, flag?, quantity?}] from script events.
    A map outside every area gets area_id and segment None."""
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
            lst = out.setdefault(item, [])
            if src not in lst:
                lst.append(src)
    return out


# -- items.json --------------------------------------------------------------------------

def item_entry(i: int, name: str, description: str, raw: dict, tm_move: tuple[int, str] | None,
               sources: list[dict]) -> dict:
    he = raw.get("hold_effect")
    ptr = raw.get("effect_ptr")
    e = {
        "id": i, "name": name,
        "pocket": POCKET_NAMES.get(raw.get("pocket", 0), str(raw.get("pocket", 0))),
        "price": raw.get("price"), "description": description,
        "hold_effect": he, "hold_effect_name": hold_effect_name(he) if he is not None else None,
        "hold_param": raw.get("hold_param"), "battle_usage": raw.get("battle_usage"),
        "field_use": raw.get("field_use"), "importance": raw.get("importance"),
        "fling_power": raw.get("fling_power"),
    }
    if tm_move:
        e["tm_move"], e["tm_move_name"] = tm_move
    e["effect_ptr"] = f"0x{ptr:08X}" if ptr and _is_ptr(ptr) else None
    e["sources"] = sources
    return e


def decode_items(ctx, fields: dict[str, int], sources: dict[int, list[dict]]) -> dict:
    rom, t = ctx.rom, ctx.tables
    addr, stride, count = _items(t)
    tms = tm_moves(rom, t)
    out: dict = {}
    for i in range(1, count):
        it = t.item(i)
        if not it.name:
            continue                                     # blank name = unused id
        raw = read_item_fields(rom, addr + i * stride, fields)
        tm = (tms[i], t.move(tms[i]).name) if i in tms else None
        out[str(i)] = item_entry(i, it.name, it.description, raw, tm, sources.get(i, []))
    return out


def step_items(ctx) -> None:
    import json

    from pipeline.rom.extract.output import extracted_dir, write_json
    from pipeline.rom.profile import save_profile

    rep = ctx.report
    tab = ctx.profile.rom_tables["items"]
    fields, evidence, problems = find_item_fields(ctx.rom, ctx.tables)
    for p in problems:
        rep.check(f"item field {p.split(':')[0]} found", False, p)
    if "price" not in fields:
        return
    tab["fields"] = fields
    tab["evidence"] = [e for e in tab.get("evidence", []) if not e.startswith("ItemInfo ")] + \
        [f"ItemInfo {e}" for e in evidence]
    save_profile(ctx.profile)
    ctx.tables._cache = {k: v for k, v in ctx.tables._cache.items() if k[0] != "items"}
    areas = ctx.data.get("areas")
    if areas is None:
        path = extracted_dir(ctx.rom_id) / "areas.json"
        areas = json.loads(path.read_text()) if path.exists() else None
    events = ctx.data.get("script_events", [])
    data = decode_items(ctx, fields, build_sources(events, areas))
    ctx.data["items"] = data
    write_json(ctx.rom_id, "items", data)

    by_name = {v["name"]: v for v in data.values()}
    pb = by_name.get("Poké Ball", {})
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
    rep.table("items", {
        **rep.tables.get("items", {}),
        "items.json entries": len(data),
        "with a source": sum(1 for v in data.values() if v["sources"]),
        "struct": f"anchored on the name; the struct starts {ITEM_NAME_ANCHOR_TO_STRUCT:#x} before it, "
                  f"size {STRUCT_SIZE:#x} (D-084)",
        "field offsets (name-relative)": ", ".join(f"{k} {v:+#x}" for k, v in fields.items()),
        "hold effects without a name in hold_effects.py": unknown or "none",
        "evidence": evidence,
    })
    if unknown:
        rep.note(f"item hold-effect values {unknown} have no name in pipeline/rom/hold_effects.py")
