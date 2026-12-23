"""``mart`` discovery: a Poké Mart clerk's BUY and SELL screens. Self-driving: the player stands in front of a clerk
(facing them) in the unlocked overworld, with at least one item in the bag. No questions, nothing is bought or sold.

Presses A on the clerk, on the BUY / SELL entries of the clerk menu (their ROM text table is found by text, the cursor is
verified), on the first item of each list (to see the quantity prompt) and on the quantity (to see the price prompt);
everything else is B. Never presses A on a YES: the game skips the quantity window (an item with importance on BUY, a
single held item on SELL) and asks YES/NO at once, so the second A is pressed only when the message the first A wrote
is not already the price prompt.

What it finds, each from what the screen did:
- ``mode_signatures.mart_list``: callback2 of the buy list (the clerk menu is an overworld task, like the PC menu).
- ``sMartInfo.itemList``: a pointer variable (EWRAM) to the ROM list of item ids this clerk sells, followed by its
  u16 item count: found by structure (the ids all exist in items.json, the list ends with 0, the count word matches).
  The list differs per clerk and per badge count (several shop variants), so the tool reads it live every time.
- ``layouts.Mart``: the clerk menu's ROM text table (BUY, SELL, QUIT), ``sell_bag_callback`` (the bag opened by SELL:
  callback2 = the bag's, told apart from the field bag by gBagPosition.bagCallback), ``sell_divisor`` (items.json price
  over the offered price: this ROM pays a quarter, not the vanilla half) and the observed prompt texts (the money and
  quantities in them are parsed, not assumed).
"""
from __future__ import annotations

import re
import struct

from pipeline.battle.screen import flat
from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import EWRAM, Found, ROM_RANGE, snapshot
from pipeline.rom.discover.pc_storage import _Drv, faced_place, find_text_table, rom_text
from pipeline.world.rom_image import ROM_BASE, RomImage

PRODUCES = ("mode:mart_list", "symbol:sMartInfo.itemList", "layout:Mart")
NEEDS = ("gMain", "sMenu", "gWindows", "sLockFieldControls", "gStringVar4", "gBagPosition")
MENU = ("BUY", "SELL", "QUIT")
MAX_LIST = 60
BUY_RE = re.compile(r"^(.+?)\? and you wanted (\d+)\?.*?will be\D*([\d,]+)")
SELL_RE = re.compile(r"pay\D*([\d,]+)")


def money(s: str) -> int:
    return int(s.replace(",", ""))


def parse_buy_prompt(text: str) -> tuple[str, int, int] | None:
    """(item name, quantity, total price) from "<Item>? And you wanted 3? That will be ¥600." (the name keeps its case)"""
    flat_text = " ".join(text.split())
    m = BUY_RE.search(flat_text.lower())
    if not m:
        return None
    return flat_text[:len(m.group(1))], int(m.group(2)), money(m.group(3))


def parse_sell_prompt(text: str) -> int | None:
    """The total offered from "I can pay ¥50. Would that be okay?" """
    m = SELL_RE.search(flat(text))
    return money(m.group(1)) if m else None


def find_item_list(ewram: bytes, data: bytes, items: dict) -> list[tuple[int, int, list[int]]]:
    """(pointer address, ROM list address, ids) for EWRAM words that point at a 0-terminated list of known item ids
    whose length equals the u16 right after the pointer."""
    out = []
    for i in range(0, len(ewram) - 7, 4):
        v = struct.unpack_from("<I", ewram, i)[0]
        if not ROM_RANGE[0] <= v < ROM_RANGE[1]:
            continue
        count = struct.unpack_from("<H", ewram, i + 4)[0]
        if not 1 <= count <= MAX_LIST:
            continue
        o = v - ROM_BASE
        if o % 2 or o + 2 * (count + 1) > len(data):
            continue
        ids = list(struct.unpack_from(f"<{count}H", data, o))
        if data[o + 2 * count:o + 2 * count + 2] == b"\0\0" and all(str(x) in items for x in ids) and len(set(ids)) == count:
            out.append((EWRAM[0] + i, v, ids))
    return out


class _MartDrv(_Drv):
    def __init__(self, c: EmuClient, out: Found):
        super().__init__(c, out)
        self.bp = out.symbols["gBagPosition"].addr

    def bag_cb(self) -> int:
        return struct.unpack("<I", self.c.read(self.bp, 4))[0]

    def prompt(self) -> bool:
        return self.lock() == 1 and self.prompt_open()

    def msg(self) -> str:
        from pipeline.rom.charmap import decode_text
        return decode_text(self.c.read(self.str4, 200))


def step_mart(c: EmuClient, out: Found, rom: RomImage | None, items: dict | None, places: list | None = None) -> bool:
    missing = [n for n in NEEDS if n not in out.symbols]
    if "overworld" not in out.mode_signatures:
        missing.append("mode_signatures.overworld")
    if "field_bag_callback" not in (out.layouts.get("FieldMenus") or {}):
        missing.append("layouts.FieldMenus.field_bag_callback")
    if rom is None:
        missing.append("a ROM")
    if not items:
        missing.append("extracted/items.json (nuz extract)")
    if missing:
        out.pending["mart"] = f"needs {', '.join(missing)}; pressed nothing"
        return False
    d = _MartDrv(c, out)
    if not d.in_overworld():
        out.pending["mart"] = "not standing in the unlocked overworld: stand in front of a clerk, facing them; pressed nothing"
        return False
    why = faced_place(c, out, places, "mart")
    if why:
        out.pending["mart"] = f"{why}: stand in front of a Mart clerk, facing them; pressed nothing"
        return False
    out.pending.pop("mart", None)
    data = rom.bytes_at(ROM_BASE, len(rom))
    notes: dict = {}
    try:
        ok = _drive(c, out, d, data, items, notes)
    finally:
        back = _leave(d)
    if not back:
        out.pending["mart.exit"] = "B did not return to the unlocked overworld: close the shop by hand"
        ok = False
    else:
        out.pending.pop("mart.exit", None)
    out.layouts.setdefault("Mart", {})["evidence"] = notes
    return ok


def _leave(d: _MartDrv) -> bool:
    for _ in range(12):
        d.c.advance(30)
        if d.in_overworld():
            d.c.advance(30)
            if d.in_overworld():
                return True
        else:
            d.tap("B", 80)
    return d.in_overworld()


def _pocket_count(bp) -> int:
    """The pockets struct BagPosition holds, from its recorded size (battle_bag takes it from the engine's pockets)."""
    return (bp.size - 8) // 4


def _bag_first_rows(c: EmuClient, out: Found, items: dict) -> list[dict] | None:
    """[items.json record of the item under the cursor of the pocket on screen] when it has a price, else []; None when
    the cursor cannot be read. A in the sell bag sells scroll + cursor of the shown pocket, not row 0: the game keeps
    cursorPosition[n] at +8, then scrollPosition[n], of struct BagPosition (as exec/menus.bag_pos). The sell bag opens
    on the last-viewed pocket, so the pocket byte says which one is shown (a cursor past the last row is CLOSE BAG)."""
    from types import SimpleNamespace
    from pipeline.state.bag import read_bag

    bp, psym = out.symbols["gBagPosition"], out.symbols.get("gBagPosition.pocket")
    off = psym.addr - bp.addr if psym else 5
    if bp.size < 8 + 4 * 5 or not 0 <= off < bp.size:
        return None
    raw, n = c.read(bp.addr, bp.size), _pocket_count(bp)
    pk = raw[off]
    name = next((n for n, r in out.layouts["Bag"]["pockets"].items() if r.get("index") == pk), None)
    if name is None or pk >= n:
        return []
    row = struct.unpack_from("<H", raw, 8 + 2 * n + 2 * pk)[0] + struct.unpack_from("<H", raw, 8 + 2 * pk)[0]
    rows = read_bag(c, SimpleNamespace(symbols=out.symbols, layouts=out.layouts), items).get(name)
    rec = items.get(str(rows[row]["id"])) if isinstance(rows, list) and row < len(rows) else None
    return [rec] if rec and rec.get("price") else []


def _clerk_menu(d: _MartDrv, entry: int, data: bytes, table: int) -> bool:
    """Cursor to menu entry ``entry`` (verified), A."""
    for _ in range(4):
        cur = d.menu()["cursor"]
        if cur == entry:
            break
        before = cur
        d.tap("Down" if cur < entry else "Up", 40)
        if d.menu()["cursor"] == before:
            return False
    if d.menu()["cursor"] != entry:
        return False
    d.tap("A", 90)
    return True


def _open_clerk(d: _MartDrv) -> bool:
    d.tap("A", 60)
    for _ in range(12):
        if d.prompt() and d.menu()["n"] == len(MENU):
            return True
        if d.lock() == 1 and not d.prompt_open() and "welcome" in flat(d.msg()):
            d.tap("A", 60)
        else:
            d.c.advance(30)
    return d.prompt() and d.menu()["n"] == len(MENU)


def _quantity_a(d: _MartDrv) -> None:
    """Quantity 1: A once the quantity window has overwritten the printed question in gStringVar4 (buy: x01, sell: its
    price). An A while the question still prints only finishes the text (D-551)."""
    question = d.msg()
    d.wait(lambda: d.msg() != question, 20, 10)
    d.tap("A", 90)


def _drive(c: EmuClient, out: Found, d: _MartDrv, data: bytes, items: dict, notes: dict) -> bool:
    lay: dict = out.layouts.setdefault("Mart", {})
    if not _open_clerk(d):
        out.pending["mart"] = "A did not open the clerk's BUY / SELL / QUIT menu (stand facing the clerk); B pressed to leave"
        return False
    tables = find_text_table(data, MENU, 8)
    if len(tables) != 1 or d.menu()["cursor"] != 0:
        out.pending["mart"] = f"{len(tables)} ROM tables list {MENU}, cursor {d.menu()['cursor']}; nothing selected"
        return False
    lay["menu_table"], lay["menu"] = tables[0], list(MENU)
    over = out.mode_signatures["overworld"]
    notes["clerk"] = f"A opens a 3-entry menu (overworld task); the ROM {{text, func}} table at 0x{tables[0]:08X} lists {list(MENU)}"
    # BUY ------------------------------------------------------------------------------------------------
    if not _clerk_menu(d, 0, data, tables[0]) or not d.wait(lambda: d.cb2() != over, 30, 15):
        out.pending["mart_list"] = "A on BUY did not open the buy list (callback2 never changed)"
        return False
    c.advance(90)
    sig = d.cb2()
    out.mode_signatures["mart_list"] = sig
    ews = snapshot(c)[EWRAM[0]]
    lists = find_item_list(ews, data, items)
    if len(lists) != 1:
        out.pending["sMartInfo.itemList"] = f"{len(lists)} EWRAM pointers to a 0-terminated item-id list followed by its count"
        return False
    ptr, rom_list, ids = lists[0]
    out.add("sMartInfo.itemList", ptr, 8, f"pointer to the ROM list of {len(ids)} item ids {ids} at 0x{rom_list:08X}, followed by "
            "the u16 item count (read live: the list changes per clerk and badge count)")
    before = d.msg()
    d.tap("A", 90)                        # the first item: its quantity window, or the YES/NO price prompt (nothing is bought)
    if d.lock() != 1 or d.cb2() != sig:
        out.pending["mart"] = "A on the first list item left the buy list"
        return False
    if not d.wait(lambda: d.msg() != before, 10, 10):
        out.pending["mart"] = "A on the first list item wrote no message; B pressed to leave"
        return False
    if parse_buy_prompt(d.msg()) is None and "that'll be" not in flat(d.msg()):
        _quantity_a(d)                    # quantity 1: the price prompt (a YES/NO that is never answered)
        d.wait(lambda: parse_buy_prompt(d.msg()) is not None, 10, 10)
    parsed = parse_buy_prompt(d.msg())
    name = (items.get(str(ids[0])) or {}).get("name")
    price = (items.get(str(ids[0])) or {}).get("price")
    if parsed is None or parsed[0].casefold() != str(name).casefold() or parsed[1:] != (1, price):  # the ROM may print capitals
        out.pending["mart"] = f"the price prompt reads {d.msg()!r}: expected {name!r} x 1 for {price}"
        return False
    notes["buy_prompt"] = (f"A on item 1 opens the quantity window (it overwrites gStringVar4 with its own text); A again: {d.msg()!r}: "
                           f"(item, quantity, total) parsed = {parsed}, total = items.json price x quantity")
    if not _leave(d):
        return False
    # SELL -------------------------------------------------------------------------------------------------
    if not _open_clerk(d):
        out.pending["mart"] = "the clerk menu did not open a second time"
        return False
    field_cb = out.layouts["FieldMenus"]["field_bag_callback"]
    if not _clerk_menu(d, 1, data, tables[0]) or not d.wait(lambda: d.cb2() == out.mode_signatures.get("bag") and d.bag_cb() != field_cb, 30, 15):
        out.pending["Mart.sell_bag_callback"] = "A on SELL did not open the bag with a bag callback other than the field bag's"
        return False
    lay["sell_bag_callback"] = d.bag_cb()
    c.advance(60)
    for _ in range(max(5, _pocket_count(out.symbols["gBagPosition"]))):     # the remembered pocket may hold nothing sellable: Right to the next one
        cands = _bag_first_rows(c, out, items)
        if cands is None:
            out.pending["Mart.sell_divisor"] = ("gBagPosition is too small to hold the per-pocket cursor and scroll: the sold "
                                                "row is unknown; B pressed to leave")
            return False
        if cands:
            break
        d.tap("Right", 30)
        c.advance(30)
    else:
        out.pending["Mart.sell_divisor"] = ("no pocket of the sell bag has a sellable item under its cursor: hold a sellable "
                                            "item in the shown pocket, cursor on it; B pressed to leave")
        return False
    before = d.msg()
    d.tap("A", 90)                        # the first row: the sell quantity window, or (one held) the YES/NO offer at once
    if not d.wait(lambda: d.msg() != before, 10, 10):
        out.pending["Mart.sell_divisor"] = "A on the first bag row wrote no message; B pressed to leave"
        return False
    if parse_sell_prompt(d.msg()) is None:
        _quantity_a(d)                    # quantity 1: "I can pay X. Would that be okay?" (never answered)
        d.wait(lambda: parse_sell_prompt(d.msg()) is not None, 10, 10)
    offer = parse_sell_prompt(d.msg())
    divs = {rec["price"] // offer for rec in cands if offer and rec["price"] % offer == 0 and rec["price"] // offer in (2, 3, 4, 5, 8)}
    if offer is None or len(divs) != 1:
        out.pending["Mart.sell_divisor"] = (f"the sell prompt reads {d.msg()!r}; first row of the shown pocket "
                                            f"{[r['name'] for r in cands]} gives divisors {sorted(divs)} (need exactly one)")
        return False
    sold = ", ".join(r["name"] for r in cands if r["price"] // offer in divs and r["price"] % offer == 0)
    rec = {"price": offer * next(iter(divs)), "name": sold}
    lay["sell_divisor"] = rec["price"] // offer
    notes["sell"] = (f"SELL opens the bag with callback 0x{lay['sell_bag_callback']:08X} (the field bag's is 0x{field_cb:08X}); "
                     f"1 x {sold} (price {rec['price']}) -> {d.msg()!r}: offer {offer} = price / {lay['sell_divisor']}")
    return True
