"""TM/HM items: which item ids are TMs/HMs and the move each teaches.

Seaglass `ItemInfo` is an 84-byte struct, but `rom_tables["items"]` is anchored on the NAME field,
so `entry` below is the item's name address. The struct starts 0x14 before the name:
  -0x14 u32 price, -0x10 u16 secondaryId, ... name[44] @0 (the anchor), +45 u8 pocket ...
  secondaryId, for TM/HM items, is the move id (Tm01 = item 582; ITEM_HM01 is 682).
  pocket @ name+45 (3 = TM/HM; 1 items, 2 balls, 4 berries, 5 key items), after the 44-byte name,
  so it lies inside the item's own struct. Unassigned TM slots carry 0 and are not in `tm_moves`.
Reading the move at name+0x44 (the old offset) lands in the NEXT item's struct (its secondaryId is
at name+0x54-0x10 = +0x44) and shifts every TM/HM by one item (D-084).
"""
from __future__ import annotations

from pipeline.rom.tables import _addr

ITEM_POCKET_OFF = 45
ITEM_NAME_ANCHOR_TO_STRUCT = 0x14   # the ItemInfo struct starts this far before the name
ITEM_MOVE_OFF = 4 - ITEM_NAME_ANCHOR_TO_STRUCT   # secondaryId u16 @ struct+4 = name-0x10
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
