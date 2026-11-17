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
MAX_QTY = 999
MAX_WINDOW = 0x1000          # bytes read around the anchor while looking for the bag zone


def _items(items: dict) -> dict[int, dict]:
    return {int(k): v for k, v in items.items()}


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


def find_pockets(sb1: bytes, key16: int, items: dict, anchor: int) -> dict[str, dict]:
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
        if len(pockets) == 1 and next(iter(pockets)) in POCKETS:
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


def read_bag(client, profile, items: dict) -> dict[str, list[dict] | str]:
    """{pocket name: [{id, name, qty}] or "not_discovered"}. SaveBlock pointers and the key are read
    on every call (they move between sessions). Items whose ``items.json`` pocket is another one are
    left out of a pocket (its slot count is an upper bound that may reach into unfound pockets)."""
    sy = profile.symbols
    pockets = (profile.layouts.get("Bag") or {}).get("pockets") or {}
    need = ("gSaveBlock1Ptr", "gSaveBlock2Ptr", "sb2.encryptionKey")
    if not pockets or any(n not in sy for n in need):
        return {p: NOT_DISCOVERED for p in POCKETS}
    items = _items(items)
    p1, p2 = client.read_many([(sy["gSaveBlock1Ptr"].addr, 4), (sy["gSaveBlock2Ptr"].addr, 4)])
    sb1, sb2 = struct.unpack("<I", p1)[0], struct.unpack("<I", p2)[0]
    names = [n for n in POCKETS if n in pockets]
    blobs = client.read_many([(sb1 + pockets[n]["offset"], 4 * pockets[n]["slots"]) for n in names]
                             + [(sb2 + sy["sb2.encryptionKey"].addr, 4)])
    key16 = struct.unpack("<I", blobs[-1])[0] & 0xFFFF
    out: dict[str, list[dict] | str] = {}
    for n in POCKETS:
        if n not in pockets:
            out[n] = NOT_DISCOVERED
            continue
        rows = []
        for item, qty in decode_slots(blobs[names.index(n)], key16):
            if not item:
                continue
            rec = items.get(item)
            if rec is not None and rec.get("pocket") != n:
                continue
            rows.append({"id": item, "name": rec["name"] if rec else f"item {item}", "qty": qty})
        out[n] = rows
    return out
