"""Development cheats for TEST runs only (`nuz dev ...`): give an item, set money, heal the party, set a battle move.

CLI only, never an MCP tool, and never in a real run: every command refuses unless the active run (the one in
.nuz/session.json) has story ``pipeline-tests`` and status ``active`` in its run.json. Values are written through
the bridge client the way the game stores them (a bag slot is u16 id, u16 quantity XOR the live encryption key's
low 16 bits; money is a u32 XOR the full key; the pockets are the live ``gBagPockets`` entries), re-read to verify,
and recorded as a ``cheat`` event (source ``user``) in the test run's events.jsonl.
"""
from __future__ import annotations

import json
import struct

from pipeline import paths
from pipeline.run.context import active_run, load_run_json
from pipeline.run.events import EventLog

TEST_STORY = "pipeline-tests"
MAX_QTY = 999


class DevError(Exception):
    def __init__(self, msg: str = "", data: dict | None = None):
        super().__init__(msg)
        self.data = data          # set when the write already happened: the caller still logs it (verified: false)


def require_test_run(rom_id: str, allow_no_run: bool = False):
    """The active run when it is an active `pipeline-tests` run of ``rom_id``, else DevError. With ``allow_no_run``
    no active run at all passes too (returns None): discovery while onboarding a ROM, before any run exists."""
    run = active_run()
    if run is None:
        if allow_no_run:
            return None
        raise DevError("no active run (.nuz/session.json); start a test run first")
    if run.rom_id != rom_id:
        raise DevError(f"the active run is for {run.rom_id}, not {rom_id}")
    info = load_run_json(run.dir)
    if info.get("story") != TEST_STORY or info.get("status") != "active":
        raise DevError(f"cheats only work in an active run of story {TEST_STORY!r} (this one: story "
                       f"{info.get('story')!r}, status {info.get('status')!r}); real runs never cheat")
    return run


def log_cheat(run, what: str, data: dict) -> str:
    return EventLog(run.dir / "events.jsonl").open().append("cheat", {"what": what, **data}, source="user")


def _keys(client, profile) -> tuple[int, int, int]:
    s = profile.symbols
    got = client.read_many([(s["gSaveBlock1Ptr"].addr, 4), (s["gSaveBlock2Ptr"].addr, 4)])
    sb1, sb2 = struct.unpack("<I", got[0])[0], struct.unpack("<I", got[1])[0]
    key = struct.unpack("<I", client.read(sb2 + s["sb2.encryptionKey"].addr, 4))[0]
    return sb1, sb2, key


def _pocket_region(client, profile, sb1: int, pocket: str) -> tuple[int, int]:
    """(address, slot count) of a pocket from the live gBagPockets entry (the SaveBlock moves between sessions)."""
    rec = ((profile.layouts.get("Bag") or {}).get("pockets") or {}).get(pocket)
    if rec is None:
        raise DevError(f"the {pocket} pocket is not discovered (nuz discover --only bag)")
    tbl = profile.symbols.get("gBagPockets")
    if tbl is not None and "index" in rec:
        ptr, cap = struct.unpack("<IB", client.read(tbl.addr + 8 * rec["index"], 5))
        return ptr, cap
    return sb1 + rec["offset"], rec["slots"]


def give_item(client, profile, items: dict, name: str, qty: int = 1) -> dict:
    """Add ``qty`` of the item called ``name`` to the bag (an existing stack grows, else the first empty slot)."""
    by = {v["name"].lower(): v for v in items.values() if v.get("name")}
    rec = by.get(name.strip().lower())
    if rec is None:
        import difflib
        raise DevError(f"unknown item {name!r}; close: {difflib.get_close_matches(name.lower(), list(by), n=3)}")
    if not 1 <= qty <= MAX_QTY:
        raise DevError(f"quantity is 1..{MAX_QTY}")
    sb1, _, key = _keys(client, profile)
    addr, cap = _pocket_region(client, profile, sb1, rec["pocket"])
    key16 = key & 0xFFFF
    raw = client.read(addr, 4 * cap)
    slots = [struct.unpack_from("<HH", raw, 4 * i) for i in range(cap)]
    iid = rec["id"]
    idx = next((i for i, (it, _) in enumerate(slots) if it == iid), None)
    if idx is not None:
        new = min(MAX_QTY, (slots[idx][1] ^ key16) + qty)
    else:
        idx = next((i for i, (it, _) in enumerate(slots) if it == 0), None)
        if idx is None:
            raise DevError(f"the {rec['pocket']} pocket is full")
        new = qty
    client.write(addr + 4 * idx, struct.pack("<HH", iid, new ^ key16))
    out = {"item": rec["name"], "item_id": iid, "pocket": rec["pocket"], "slot": idx, "qty": new}
    got_id, got_q = struct.unpack("<HH", client.read(addr + 4 * idx, 4))
    if (got_id, got_q ^ key16) != (iid, new):
        raise DevError(f"verification failed: slot {idx} reads {got_id} x{got_q ^ key16}, wrote {iid} x{new}", out)
    return out


def set_money(client, profile, amount: int) -> dict:
    s = profile.symbols
    if "sb1.money" not in s or "sb2.encryptionKey" not in s:
        raise DevError("money is not discovered (nuz discover --only flags)")
    if not 0 <= amount <= 999_999:
        raise DevError("money is 0..999999")
    sb1, _, key = _keys(client, profile)
    a = sb1 + s["sb1.money"].addr
    before = struct.unpack("<I", client.read(a, 4))[0] ^ key
    client.write(a, struct.pack("<I", amount ^ key))
    after = struct.unpack("<I", client.read(a, 4))[0] ^ key
    if after != amount:
        raise DevError(f"verification failed: money reads {after}, wrote {amount}", {"money_before": before, "money": after})
    return {"money_before": before, "money": after}


PARTY_STRIDE, HP_OFF, MAXHP_OFF, STATUS_OFF = 100, 0x56, 0x58, 0x50


def heal_party(client, profile) -> dict:
    """Full HP and no status for every party member (PP is left alone: it sits in encrypted substructs)."""
    s = profile.symbols
    n = client.read(s["gPlayerPartyCount"].addr, 1)[0]
    base = s["gPlayerParty"].addr
    healed = []
    for i in range(min(n, 6)):
        a = base + i * PARTY_STRIDE
        maxhp = struct.unpack("<H", client.read(a + MAXHP_OFF, 2))[0]
        client.write(a + HP_OFF, struct.pack("<H", maxhp))
        client.write(a + STATUS_OFF, struct.pack("<I", 0))
        healed.append(struct.unpack("<H", client.read(a + HP_OFF, 2))[0] == maxhp)
    if not all(healed):
        raise DevError("verification failed: some HP did not stick", {"healed": n})
    return {"healed": n}


def set_battle_move(client, profile, tables, pos: str, slot: int, move: str) -> dict:
    """Put ``move`` with its full PP in move ``slot`` of our battler at ``pos`` (left/right) in ``gBattleMons``.

    Only the battle copy: the party data (encrypted) is untouched, so it lasts for this battle only.
    """
    from pipeline.battle.seats import BATTLER
    from pipeline.rom.tables import TablesError
    if pos not in ("left", "right"):
        raise DevError(f"position is left or right, not {pos!r}")
    if not 0 <= slot <= 3:
        raise DevError("move slot is 0..3")
    s, lay = profile.symbols, profile.layouts.get("BattlePokemon") or {}
    if not {"species", "moves", "pp"} <= set(lay) or "gBattleMons" not in s or "gMain" not in s:
        raise DevError("BattlePokemon moves/pp are not discovered (nuz discover --only battle)")
    mid = int(move) if move.strip().isdigit() else tables.move_id(move.strip())
    try:
        new = tables.move(mid) if mid else None
    except TablesError:
        new = None
    if new is None or not new.name:
        import difflib
        close = difflib.get_close_matches(move.strip().lower(), list(getattr(tables, "_move_ids", None) or {}), n=3)
        raise DevError(f"unknown move {move!r}; close: {close}")
    if profile.mode_signatures.get("battle") != struct.unpack("<I", client.read(s["gMain"].addr + 4, 4))[0]:
        raise DevError("not in a battle")
    b = BATTLER[pos]
    a = s["gBattleMons"].addr + b * int(profile.layouts["BattlePokemon.stride"])
    if struct.unpack("<H", client.read(a + lay["species"], 2))[0] == 0:
        raise DevError(f"no Pokémon at {pos} (battler {b} is empty)")
    ma, pa = a + lay["moves"] + 2 * slot, a + lay["pp"] + slot
    old_id, old_pp = struct.unpack("<H", client.read(ma, 2))[0], client.read(pa, 1)[0]
    out = {"pos": pos, "battler": b, "slot": slot, "old_move": tables.move(old_id).name if old_id else None,
           "old_pp": old_pp, "move": new.name, "move_id": new.id, "pp": new.pp}
    client.write(ma, struct.pack("<H", new.id))
    client.write(pa, bytes([new.pp]))
    got = (struct.unpack("<H", client.read(ma, 2))[0], client.read(pa, 1)[0])
    if got != (new.id, new.pp):
        raise DevError(f"verification failed: slot {slot} reads move {got[0]} pp {got[1]}, wrote {new.id} pp {new.pp}", out)
    return out


def load_tables(rom_id: str, profile):
    from pipeline.launch.launch import find_rom
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage
    return RomTables(RomImage(find_rom(rom_id)), profile)


def load_items(rom_id: str) -> dict:
    return json.loads((paths.rom_dir(rom_id) / "extracted" / "items.json").read_text())
