"""TM/HM items: which item ids are TMs/HMs and the move each teaches.

Seaglass `ItemInfo` (84-byte entries at `rom_tables["items"]`), confirmed on decoded values:
  +45 u8  pocket (3 = TM/HM; 1 items, 2 balls, 4 berries, 5 key items)
  +68 u16 secondaryId, which for TM/HM items is the move id (Tm01 = item 582 -> Dragon Claw;
          the header's ITEM_TM01 is 582 and ITEM_HM01 is 682, matching). Unassigned TM slots
          (Tm60.. in Seaglass) carry 0 and are not in `tm_moves`.
"""
from __future__ import annotations

from pipeline.rom.tables import _addr

ITEM_NAME_LEN = 44
ITEM_POCKET_OFF = 45
ITEM_MOVE_OFF = 68
POCKET_TM_HM = 3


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


def item_name(rom, tables, item_id: int) -> str | None:
    """Item name by id. The profile's `items` count (717 on Seaglass) stops short of the real
    table (828 entries, from the object item-ball native's bound check), so ids past `count`
    are read by stride and kept only when the name text decodes cleanly."""
    try:
        return tables.item(item_id).name.strip() or None
    except Exception:
        pass
    try:
        addr, stride, count = _items(tables)
        if item_id < 0 or item_id >= count + 512:
            return None
        name = tables._text(addr + item_id * stride, ITEM_NAME_LEN).strip()
    except Exception:
        return None
    bad = name.count("\ufffd")
    if len(name) < 3 or bad * 2 > len(name) or not name.replace("\ufffd", "?").isprintable():
        return None
    return name.replace("\ufffd", "?")
