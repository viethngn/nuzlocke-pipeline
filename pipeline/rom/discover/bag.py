"""``bag`` step: every bag pocket's SaveBlock1 offset, from RAM reads only (no buttons, no asking).

Anchored on ``sb1.bagPokeBalls`` and ``sb2.encryptionKey`` (found by the interactive ``battle_bag``
step); pockets the current save holds no item of stay undiscovered until the step is re-run.
"""

from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import Found
from pipeline.rom.discover.core import EWRAM_IWRAM, snapshot
from pipeline.state.bag import ENTRY, MAX_WINDOW, SB1_SPAN, _tiles, find_pocket_table, find_pockets, name_pockets, pocket_order

BAG_PENDING = "layouts.Bag.pockets"


def step_bag_pockets(c: EmuClient, out: Found, items: dict | None, profile=None) -> bool:
    order = pocket_order(profile)
    sy = out.symbols
    need = [n for n in ("gSaveBlock1Ptr", "gSaveBlock2Ptr", "sb1.bagPokeBalls", "sb2.encryptionKey")
            if n not in sy]
    if need:
        out.pending[BAG_PENDING] = f"needs {', '.join(need)} in the profile (run battle_bag)"
        return False
    if not items:
        out.pending[BAG_PENDING] = "needs extracted/items.json (run `nuz extract`)"
        return False
    p1, p2 = c.read_many([(sy["gSaveBlock1Ptr"].addr, 4), (sy["gSaveBlock2Ptr"].addr, 4)])
    sb1, sb2 = struct.unpack("<I", p1)[0], struct.unpack("<I", p2)[0]
    anchor = sy["sb1.bagPokeBalls"].addr
    lo = max(0, anchor - MAX_WINDOW)
    data, key = c.read_many([(sb1 + lo, 2 * MAX_WINDOW), (sb2 + sy["sb2.encryptionKey"].addr, 4)])
    key16 = struct.unpack("<I", key)[0] & 0xFFFF
    found = find_pockets(b"\0" * lo + data, key16, items, anchor, order)
    if not found:
        out.pending[BAG_PENDING] = (f"no pocket confirmed: no run of items of one pocket around "
                                    f"SaveBlock1+0x{anchor:X}")
        return False
    out.pending.pop(BAG_PENDING, None)
    bag = out.layouts.setdefault("Bag", {})
    content = {n: r["offset"] for n, r in found.items()}
    tables = find_pocket_table(snapshot(c, EWRAM_IWRAM), sb1, content)
    known = sy.get("gBagPockets")
    if known is not None and len(tables) != 1:
        # a symbol file names the table: read it there, one pocket seen by contents is enough (the search needs two, D-552)
        raw = c.read(known.addr, known.size)
        table = [(p - sb1, n) for p, n in (struct.unpack_from("<IB", raw, o)
                                           for o in range(0, known.size - ENTRY + 1, ENTRY))]
        if (all(0 <= o < SB1_SPAN and o % 4 == 0 and n for o, n in table) and _tiles(table)
                and set(content.values()) <= {o for o, _ in table}):
            tables = [(known.addr, table)]
    if len(tables) != 1:
        out.pending["gBagPockets"] = (f"{len(tables)} candidate table(s) of SaveBlock1 pocket pointers holding "
                                      f"{', '.join(f'{n}@+0x{o:X}' for n, o in content.items())}; pockets kept "
                                      f"from contents only (slot counts are upper bounds)")
        bag["pockets"] = found
        return True
    addr, table = tables[0]
    out.pending.pop("gBagPockets", None)
    named = name_pockets(table, content, order)
    out.add("gBagPockets", addr, ENTRY * len(table),
            f"{len(table)} consecutive 8-byte entries (SaveBlock1 pointer, u8 capacity); regions tile "
            f"SaveBlock1+0x{min(o for o, _ in table):X}..0x{max(o + 4 * n for o, n in table):X}; entries for "
            + ", ".join(f"{n} (+0x{o:X}, found by contents)" for n, o in content.items()))
    pockets = {}
    for r in named:
        ev = [f"gBagPockets[{r['index']}] = SaveBlock1+0x{r['offset']:X}, capacity {r['slots']} (exact)"]
        if r["named_by"] == "contents":
            ev += found[r["name"]]["evidence"][:1]
        else:
            ev.append(f"no item in this pocket yet; named by {r['named_by']} (index {r['index']}); unverified")
        pockets[r["name"]] = {"index": r["index"], "offset": r["offset"], "slots": r["slots"],
                              "named_by": r["named_by"], "unverified": r["named_by"] != "contents",
                              "evidence": ev}
    bag["pockets"] = pockets
    return True
