"""Bag pockets in SaveBlock1: find them from RAM evidence, read them live.

A slot is ``u16 item id, u16 quantity XOR (encryptionKey & 0xFFFF)``; an empty slot is item 0 with
the quantity field equal to the key. Three pocket numberings exist and are never converted into one
another: the item struct's pocket field (``items.json`` ``pocket``, a name), the order of the arrays
in SaveBlock1 (only the offsets below) and the bag screen's tab order (``layouts.Bag.balls_pocket``).
Here pockets are keyed by their ``items.json`` name.
"""

from __future__ import annotations

import struct

NOT_DISCOVERED = "not_discovered"
POCKETS = ("Items", "Poké Balls", "TM/HM", "Berries", "Key Items")
# pokeemerald-expansion's enum order of gBagPockets (a prior, not the bag screen's tab order); pocket_order per engine
ENUM_ORDER = ("Items", "Poké Balls", "TM/HM", "Berries", "Key Items")
ENTRY = 8                    # struct BagPocket { struct ItemSlot *itemSlots; u8 capacity; } with padding
SB1_SPAN = 0x10000
MAX_QTY = 999
MAX_WINDOW = 0x1000          # bytes read around the anchor while looking for the bag zone


def pocket_order(profile) -> tuple[str, ...]:
    """gBagPockets' order in items.json pocket names: the layout's enum Pocket (with the ROM's patch) on 1.15.2 on
    (H&S: Items, Medicine, Poké Balls, TM/HM, Berries, Key Items), else ENUM_ORDER."""
    from pipeline.rom.layout import load_layout
    from pipeline.rom.tables import from_layout, layout_pocket_names
    if profile is None or not from_layout(profile):
        return ENUM_ORDER
    names = layout_pocket_names(load_layout(profile).structs["item"]["pockets"])
    return tuple(names[v] for v in sorted(names))


def _items(items: dict) -> dict[int, dict]:
    return {int(k): v for k, v in items.items()}


def bag_counts(contents) -> dict[int, int] | None:
    """{item id: total quantity} over every discovered pocket of a `read_bag` result; None when none is."""
    if not isinstance(contents, dict) or not any(isinstance(v, list) for v in contents.values()):
        return None
    out: dict[int, int] = {}
    for r in (r for v in contents.values() if isinstance(v, list) for r in v):
        out[r["id"]] = out.get(r["id"], 0) + r["qty"]
    return out


def pick_id(ids, have: dict) -> int | None:
    """The id meant by a name that all of `ids` share (H&S has two Sitrus Berries): the one `have` ({id: quantity})
    has most of, else the lowest; None without ids."""
    return max(sorted(ids), key=lambda i: have.get(i, 0), default=None)


def decode_slots(raw: bytes, key16: int) -> list[tuple[int, int]]:
    """[(item id, quantity)] for every 4-byte slot of ``raw``; empty slots come out (0, 0)."""
    out = []
    for o in range(0, len(raw) - 3, 4):
        item, q = struct.unpack_from("<HH", raw, o)
        out.append((item, (q ^ key16) if item else 0 if q == key16 else -1))
    return out


def _slot_ok(item: int, qty: int, items: dict[int, dict]) -> bool:
    if item == 0:
        return qty == 0
    return item in items and 1 <= qty <= MAX_QTY


def find_pockets(sb1: bytes, key16: int, items: dict, anchor: int, names=POCKETS) -> dict[str, dict]:
    """Pockets confirmed in ``sb1`` (SaveBlock1 bytes from offset 0), anchored on the known balls
    offset ``anchor``: {pocket name: {offset, slots, evidence}}.

    The bag zone is the contiguous run of valid slots around the anchor. Inside it each maximal run
    of non-empty slots must hold items of one ``items.json`` pocket; that run's first slot is the
    pocket's offset (a pocket packs its items from slot 0). A mixed run, or a pocket that shows up
    in two runs, is not confirmed. Slot count = distance to the next confirmed pocket, or to the end
    of the zone: an upper bound, because pockets with no item in this save are invisible.
    """
    items = _items(items)
    slots = decode_slots(sb1[: len(sb1) // 4 * 4], key16)
    a = anchor // 4
    if anchor % 4 or a >= len(slots) or not _slot_ok(*slots[a], items):
        return {}
    lo = a
    while lo > 0 and _slot_ok(*slots[lo - 1], items):
        lo -= 1
    hi = a + 1
    while hi < len(slots) and _slot_ok(*slots[hi], items):
        hi += 1
    runs: list[tuple[int, int]] = []         # (first slot, last slot + 1) of non-empty runs
    i = lo
    while i < hi:
        if slots[i][0]:
            j = i
            while j < hi and slots[j][0]:
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    clean: list[tuple[str, int, int]] = []
    for s, e in runs:
        pockets = {items[slots[k][0]].get("pocket") for k in range(s, e)}
        if len(pockets) == 1 and next(iter(pockets)) in names:
            clean.append((next(iter(pockets)), s, e))
    names = [n for n, _, _ in clean]
    clean = [c for c in clean if names.count(c[0]) == 1]
    out: dict[str, dict] = {}
    for idx, (name, s, e) in enumerate(clean):
        end = clean[idx + 1][1] if idx + 1 < len(clean) else hi
        found = ", ".join(f"{items[slots[k][0]].get('name')} x{slots[k][1]}" for k in range(s, min(e, s + 4)))
        out[name] = {
            "offset": s * 4,
            "slots": end - s,
            "evidence": [
                f"{e - s} non-empty slot(s) from SaveBlock1+0x{s * 4:X}, every item in items.json pocket "
                f"{name!r}, quantities 1..{MAX_QTY} after XOR with key16 0x{key16:04X}: {found}",
                f"bag zone SaveBlock1+0x{lo * 4:X}..0x{hi * 4:X} ({hi - lo} valid slots: empty = item 0 with "
                f"quantity field == key, or a known item); slot count {end - s} runs to "
                + ("the next confirmed pocket" if idx + 1 < len(clean) else "the end of the zone")
                + "; an upper bound, pockets with no item in this save are not visible",
            ],
        }
    return out


def pocket_flags(profile) -> dict[str, bool]:
    """{pocket name: True when its name comes from the table's enum order, not yet seen by contents}."""
    pockets = (profile.layouts.get("Bag") or {}).get("pockets") or {}
    return {n: r.get("named_by") != "contents" for n, r in pockets.items()}


def read_bag(client, profile, items: dict) -> dict[str, list[dict] | str]:
    """{pocket name: [{id, name, qty}] or "not_discovered"}: the engine's pocket names (pocket_order) always, plus any
    ``pocket_<i>``. SaveBlock pointers, the key and (when the profile has ``gBagPockets``) every
    pocket's pointer are read on every call: they move between sessions. Pockets named only by the
    table's enum order are reported normally; ``pocket_flags`` says which are unverified."""
    sy = profile.symbols
    pockets = (profile.layouts.get("Bag") or {}).get("pockets") or {}
    need = ("gSaveBlock1Ptr", "gSaveBlock2Ptr", "sb2.encryptionKey")
    known = pocket_order(profile)
    if not pockets or any(n not in sy for n in need):
        return {p: NOT_DISCOVERED for p in known}
    items = _items(items)
    reads = [(sy["gSaveBlock1Ptr"].addr, 4), (sy["gSaveBlock2Ptr"].addr, 4)]
    tbl = sy.get("gBagPockets")
    if tbl is not None:
        reads.append((tbl.addr, tbl.size))
    got = client.read_many(reads)
    sb1, sb2 = struct.unpack("<I", got[0])[0], struct.unpack("<I", got[1])[0]
    live: dict[int, tuple[int, int]] = {}
    if tbl is not None:
        for i in range(tbl.size // ENTRY):
            ptr, cap = struct.unpack_from("<IB", got[2], i * ENTRY)
            live[i] = (ptr - sb1, cap)
    where = {}
    for n, r in pockets.items():
        where[n] = live.get(r.get("index"), (r["offset"], r["slots"])) if "index" in r else (r["offset"], r["slots"])
    names = list(where)
    blobs = client.read_many([(sb1 + where[n][0], 4 * where[n][1]) for n in names]
                             + [(sb2 + sy["sb2.encryptionKey"].addr, 4)])
    key16 = struct.unpack("<I", blobs[-1])[0] & 0xFFFF
    out: dict[str, list[dict] | str] = {p: NOT_DISCOVERED for p in known}
    for n in names:
        rows = []
        for item, qty in decode_slots(blobs[names.index(n)], key16):
            if item:
                rec = items.get(item)
                rows.append({"id": item, "name": rec["name"] if rec else f"item {item}", "qty": qty})
        out[n] = rows
    return out


def _tiles(entries: list[tuple[int, int]]) -> bool:
    """Do the pocket regions (offset, capacity slots) sit back to back, in some order?"""
    reg = sorted((o, o + 4 * n) for o, n in entries)
    return all(reg[i][1] == reg[i + 1][0] for i in range(len(reg) - 1))


def find_pocket_table(snap: dict[int, bytes], sb1: int, content: dict[str, int]) -> list[tuple[int, list[tuple[int, int]]]]:
    """Candidates for ``gBagPockets``: (address, [(SaveBlock1 offset, capacity)]). An entry is a
    pointer into SaveBlock1 plus a capacity 1..255; the table is a run of them whose regions tile
    one block and which holds an entry for every content-confirmed pocket offset (at least two)."""
    want = set(content.values())
    out = []
    for base, b in snap.items():
        def entry(o):
            if o < 0 or o + ENTRY > len(b):
                return None
            ptr, cap = struct.unpack_from("<IB", b, o)
            if ptr % 4 or not (sb1 <= ptr < sb1 + SB1_SPAN) or not 1 <= cap <= 255:
                return None
            return ptr - sb1, cap
        for o in range(0, len(b) - ENTRY + 1, 4):
            if entry(o) is None or entry(o - ENTRY) is not None:
                continue
            run, k = [], o
            while entry(k) is not None:
                run.append(entry(k))
                k += ENTRY
            for n in range(len(run), 1, -1):
                if _tiles(run[:n]) and len(want) >= 2 and want <= {e[0] for e in run[:n]}:
                    out.append((base + o, run[:n]))
                    break
    return out


def name_pockets(table: list[tuple[int, int]], content: dict[str, int], order=ENUM_ORDER) -> list[dict]:
    """One record per table entry: {index, name, offset, slots, named_by}. Pockets seen by contents
    keep their name; the rest take the enum-order name (`order`: pocket_order) when the confirmed ones agree with it."""
    by_off = {o: n for n, o in content.items()}
    agree = all(i < len(order) and order[i] == by_off[o]
                for i, (o, _) in enumerate(table) if o in by_off)
    out = []
    for i, (o, n) in enumerate(table):
        if o in by_off:
            name, how = by_off[o], "contents"
        elif agree and i < len(order) and order[i] not in content:
            name, how = order[i], "enum order"
        else:
            name, how = f"pocket_{i}", "unnamed"
        out.append({"index": i, "name": name, "offset": o, "slots": n, "named_by": how})
    return out
