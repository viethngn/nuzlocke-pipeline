"""Development cheats for TEST runs only (`nuz dev ...`): give or remove an item, set money, heal the party, rewrite a party
member or copy one into an empty slot, set flags, a game variable or badges, warp. Never inside a battle: no cheat may change a battle
(D-182), and every one refuses there before any write.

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
from pipeline.names import match_name
from pipeline.run import context
from pipeline.run.context import load_run_json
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
    run = context.active_run()          # at call time: a long-lived process or a test may switch runs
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


def _item(items: dict, name: str) -> dict:
    """The items.json record a typed name means, or DevError with close names."""
    by: dict = {}
    for v in items.values():
        if v.get("name"):
            by.setdefault(v["name"].lower(), v)     # of two items with one name the lowest id, as RomTables.item_id
    if (hit := match_name(name.strip(), [v["name"] for v in by.values()])) is None:
        import difflib
        raise DevError(f"unknown item {name!r}; close: {difflib.get_close_matches(name.lower(), list(by), n=3)}")
    return by[hit.lower()]


def give_item(client, profile, items: dict, name: str, qty: int = 1) -> dict:
    """Add ``qty`` of the item called ``name`` to the bag (an existing stack grows, else the first empty slot)."""
    rec = _item(items, name)
    if not 1 <= qty <= MAX_QTY:
        raise DevError(f"quantity is 1..{MAX_QTY}")
    _outside_battle(client, profile)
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


def remove_item(client, profile, items: dict, name: str, qty: int | None = None) -> dict:
    """Take ``qty`` (all when None) of the item called ``name`` out of the bag. An emptied slot becomes id 0, qty 0
    (under the key), the form the game's RemoveBagItem leaves; nothing is compacted (the game compacts when the bag
    opens)."""
    rec = _item(items, name)
    if qty is not None and qty < 1:      # no 999 cap: two slots can hold more
        raise DevError("quantity is at least 1")
    _outside_battle(client, profile)
    sb1, _, key = _keys(client, profile)
    addr, cap = _pocket_region(client, profile, sb1, rec["pocket"])
    key16 = key & 0xFFFF
    raw = client.read(addr, 4 * cap)
    slots = [struct.unpack_from("<HH", raw, 4 * i) for i in range(cap)]
    iid = rec["id"]
    held_at = [(i, q ^ key16) for i, (it, q) in enumerate(slots) if it == iid]     # one item can fill two slots
    if not held_at:
        raise DevError(f"{rec['name']} is not in the bag")
    held = sum(q for _, q in held_at)
    take = held if qty is None else qty
    if take > held:
        raise DevError(f"the bag holds {held} {rec['name']}, not {take}")
    left, wrote = take, []
    for i, q in reversed(held_at):      # the last slot first, so a full first stack stays full
        if not left:
            break
        new = q - min(q, left)
        left -= q - new
        wrote.append((i, (iid if new else 0, new)))
        client.write(addr + 4 * i, struct.pack("<HH", wrote[-1][1][0], new ^ key16))
    out = {"item": rec["name"], "item_id": iid, "pocket": rec["pocket"], "slots": [i for i, _ in wrote],
           "removed": take, "qty": held - take}
    for i, want in wrote:
        got_id, got_q = struct.unpack("<HH", client.read(addr + 4 * i, 4))
        if (got_id, got_q ^ key16) != want:
            raise DevError(f"verification failed: slot {i} reads {got_id} x{got_q ^ key16}, wrote {want[0]} x{want[1]}", out)
    return out


def set_money(client, profile, amount: int) -> dict:
    s = profile.symbols
    if "sb1.money" not in s or "sb2.encryptionKey" not in s:
        raise DevError("money is not discovered (nuz discover --only flags)")
    if not 0 <= amount <= 999_999:
        raise DevError("money is 0..999999")
    _outside_battle(client, profile)
    sb1, _, key = _keys(client, profile)
    a = sb1 + s["sb1.money"].addr
    before = struct.unpack("<I", client.read(a, 4))[0] ^ key
    client.write(a, struct.pack("<I", amount ^ key))
    after = struct.unpack("<I", client.read(a, 4))[0] ^ key
    if after != amount:
        raise DevError(f"verification failed: money reads {after}, wrote {amount}", {"money_before": before, "money": after})
    return {"money_before": before, "money": after}


PARTY_STRIDE, HP_OFF, MAXHP_OFF, STATUS_OFF = 100, 0x56, 0x58, 0x50


def heal_party(client, profile, dead=frozenset()) -> dict:
    """Full HP and no status for every party member but the dead by the run's rules (`dead`: their personalities): a
    cheat never raises the dead. PP is left alone: it sits in encrypted substructs."""
    _outside_battle(client, profile)
    s = profile.symbols
    n = client.read(s["gPlayerPartyCount"].addr, 1)[0]
    base = s["gPlayerParty"].addr
    healed, skipped = [], []
    for i in range(min(n, 6)):
        a = base + i * PARTY_STRIDE
        if struct.unpack("<I", client.read(a, 4))[0] in dead:
            skipped.append(i + 1)
            continue
        maxhp = struct.unpack("<H", client.read(a + MAXHP_OFF, 2))[0]
        client.write(a + HP_OFF, struct.pack("<H", maxhp))
        client.write(a + STATUS_OFF, struct.pack("<I", 0))
        healed.append(struct.unpack("<H", client.read(a + HP_OFF, 2))[0] == maxhp)
    if not all(healed):
        raise DevError("verification failed: some HP did not stick", {"healed": len(healed)})
    return {"healed": len(healed), **({"skipped_dead_slots": skipped} if skipped else {})}


def dead_personalities(run) -> set[int]:
    """The personalities of the run's dead (the rules' ledger folded from its log)."""
    from pipeline.nuzlocke.ledger import SHED_BIT, RunLedger
    # shortcut: a dead Shedinja's key drops SHED_BIT, so a living Ninjask sharing its personality is not healed either
    # (the safe side for a cheat); read the party species if that ever matters
    return {k & ~SHED_BIT for k in RunLedger.from_events(EventLog(run.dir / "events.jsonl")._events()).dead}


def load_tables(rom_id: str, profile):
    from pipeline.launch.launch import find_rom
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage
    return RomTables(RomImage(find_rom(rom_id)), profile)


def load_items(rom_id: str) -> dict:
    return json.loads((paths.rom_dir(rom_id) / "extracted" / "items.json").read_text())


def _named(kind: str, name: str, id_of, get):
    """(id, record) of a move or item given by name or id, or DevError with close names."""
    from pipeline.rom.tables import TablesError
    i = int(name) if name.strip().isdigit() else id_of(name.strip())
    try:
        rec = get(i) if i else None
    except TablesError:
        rec = None
    if rec is None or not rec.name:
        raise DevError(f"unknown {kind} {name!r}")
    return i, rec


def _in_battle(client, profile) -> bool:
    """Whether a battle is on (gMain's callback2 is the battle's); DevError when the profile cannot tell."""
    s, sig = profile.symbols, profile.mode_signatures.get("battle")
    if sig is None or "gMain" not in s:
        raise DevError("cannot tell whether a battle is on (no gMain or battle mode signature: nuz discover)")
    return struct.unpack("<I", client.read(s["gMain"].addr + 4, 4))[0] == sig


def _outside_battle(client, profile) -> None:
    """No cheat may change a battle (D-182): DevError in one, before any write."""
    if _in_battle(client, profile):
        raise DevError("outside a battle only: no cheat may change a battle")


def _mon_view(mon, tables) -> dict:
    from pipeline.battle.state import decode_status
    return {"level": mon.level, "exp": mon.exp, "hp": mon.hp, "max_hp": mon.max_hp,
            "status": decode_status(mon.status)["name"],
            "moves": [tables.move(m).name for m in mon.moves if m],
            "held_item": tables.item(mon.held_item).name if mon.held_item else None, "friendship": mon.friendship}


def _status1() -> dict:
    from pipeline.battle import state as b
    # a sleep counter of 3 turns: the game wakes the Pokémon when it counts down
    return {"none": 0, "slp": 3, "psn": b.STATUS1_PSN, "brn": b.STATUS1_BRN, "frz": b.STATUS1_FRZ,
            "par": b.STATUS1_PAR, "tox": b.STATUS1_TOX, "frb": b.STATUS1_FRB}


def set_party_mon(client, profile, tables, slot: int, *, level: int | None = None, exp: int | None = None,
                  exp_to_next: int | None = None, hp: int | None = None, status: str | None = None,
                  moves: list[str] | None = None, held_item: str | None = None, species: dict | None = None,
                  friendship: int | None = None) -> dict:
    """Rewrite party member ``slot`` (0-based) outside a battle: level/exp (the other follows; stats are recomputed from
    ``species``, extracted/species.json), HP, status, moves (full PP with the member's PP Ups), held item and friendship (an Egg's steps-to-hatch cycles). The
    encrypted substructs are re-encrypted and the checksum rewritten, then the member is decoded back to verify."""
    from pipeline.state.pokemon import FRIENDSHIP_OFF, PARTY_MON_SIZE, SUBSTRUCT_ORDER, Mon, decode_party_mon
    from pipeline.state.storage import calc_stats, exp_for_level, level_from_exp
    s = profile.symbols
    if "gPlayerParty" not in s or "gPlayerPartyCount" not in s:
        raise DevError("the party is not discovered (nuz discover)")
    n = min(client.read(s["gPlayerPartyCount"].addr, 1)[0], 6)
    if not 0 <= slot < n:
        raise DevError(f"party slot is 0..{n - 1}")
    if _in_battle(client, profile):
        raise DevError("outside a battle only: the battle copy would overwrite the party at the battle's end")
    st = _status1()
    if status is not None and status not in st:
        raise DevError(f"status is one of {', '.join(st)}")
    if level is not None and not 1 <= level <= 100:
        raise DevError("level is 1..100")
    if moves is not None and not 1 <= len(moves) <= 4:
        raise DevError("give 1..4 moves")
    if friendship is not None and not 0 <= friendship <= 255:
        raise DevError("friendship is 0..255")
    exp_mask, item_mask, move_mask, pp_mask = ((0x1FFFFF, 0x3FF, 0x7FF, 0x7F) if profile.layout == "expansion"
                                               else (0xFFFFFFFF, 0xFFFF, 0xFFFF, 0xFF))
    new_moves = [_named("move", m, tables.move_id, tables.move)[1] for m in moves] if moves else None
    item_id = None
    if held_item is not None:
        item_id = 0 if held_item.strip().lower() == "none" else _named("item", held_item, tables.item_id, tables.item)[0]
    if item_id is not None and item_id > item_mask or new_moves and max(m.id for m in new_moves) > move_mask:
        raise DevError("that id does not fit the party data")
    a = s["gPlayerParty"].addr + slot * PARTY_STRIDE
    raw = bytearray(client.read(a, PARTY_MON_SIZE))
    mon = decode_party_mon(bytes(raw), profile.layout)
    if not isinstance(mon, Mon):
        raise DevError(f"party slot {slot} is empty or fails its checksum")
    lv, ex, stats = mon.level, mon.exp, None
    if level is not None or exp is not None or exp_to_next is not None:
        rec = (species or {}).get(str(mon.species)) or {}
        if "growth_rate" not in rec or "base" not in rec:
            raise DevError(f"species {mon.species} has no growth_rate/base in extracted/species.json (nuz extract)")
        rate = rec["growth_rate"]
        lv = level if level is not None else level_from_exp(exp, rate) if exp is not None else mon.level
        ex = exp if exp is not None else exp_for_level(lv, rate) if level is not None else mon.exp
        if exp_to_next is not None:
            if lv >= 100:
                raise DevError("level 100 has no next level")
            ex = exp_for_level(lv + 1, rate) - exp_to_next
        lo, hi = exp_for_level(lv, rate), exp_for_level(lv + 1, rate) if lv < 100 else ex + 1
        if not lo <= ex < hi or ex > exp_mask:
            raise DevError(f"exp {ex} is not a level {lv} amount ({lo}..{hi - 1})")
        stats = calc_stats(rec["base"], mon.ivs, mon.evs, lv, mon.nature)

    key = mon.personality ^ mon.ot_id
    data = bytearray(struct.pack("<12I", *[w ^ key for w in struct.unpack_from("<12I", raw, 32)]))
    order = SUBSTRUCT_ORDER[mon.personality % 24]
    g, at = 12 * order.index("G"), 12 * order.index("A")

    def put(fmt, off, val, mask):       # keep the bits outside the field (expansion packs other data beside it)
        struct.pack_into(fmt, data, off, struct.unpack_from(fmt, data, off)[0] & ~mask | val)
    if stats:
        put("<I", g + 4, ex, exp_mask)
    if item_id is not None:
        put("<H", g + 2, item_id, item_mask)
    if friendship is not None:
        put("<B", g + FRIENDSHIP_OFF, friendship, 0xFF)
    if new_moves:
        for i in range(4):
            mv = new_moves[i] if i < len(new_moves) else None
            put("<H", at + 2 * i, mv.id if mv else 0, move_mask)
            put("<B", at + 8 + i, mv.pp + mv.pp * mon.pp_bonuses[i] // 5 if mv else 0, pp_mask)   # CalculatePPWithBonus
    struct.pack_into("<H", raw, 0x1C, sum(struct.unpack("<24H", data)) & 0xFFFF)
    raw[32:80] = struct.pack("<12I", *[w ^ key for w in struct.unpack("<12I", data)])
    max_hp = stats["hp"] if stats else mon.max_hp
    if hp is not None:
        if not 0 <= hp <= max_hp:
            raise DevError(f"hp is 0..{max_hp}")
        new_hp = hp
    else:                               # keep the damage taken; a living member stays alive
        new_hp = max(1 if mon.hp else 0, max_hp - (mon.max_hp - mon.hp))
    if stats:
        raw[0x54] = lv
        struct.pack_into("<7H", raw, HP_OFF, new_hp, max_hp, *(stats[k] for k in ("atk", "def", "spe", "spa", "spd")))
    else:
        struct.pack_into("<H", raw, HP_OFF, new_hp)
    if status is not None:
        struct.pack_into("<I", raw, STATUS_OFF, st[status])
    client.write(a, bytes(raw))
    got = decode_party_mon(client.read(a, PARTY_MON_SIZE), profile.layout)
    out = {"slot": slot, "before": _mon_view(mon, tables)}
    if not isinstance(got, Mon):
        raise DevError(f"verification failed: slot {slot} reads {got}", out)
    out["after"] = _mon_view(got, tables)
    want = {"level": lv, "exp": ex, "hp": new_hp, "max_hp": max_hp}
    if status is not None:
        from pipeline.battle.state import decode_status
        want["status"] = decode_status(st[status])["name"]
    if new_moves:
        want["moves"] = [m.name for m in new_moves]
    if item_id is not None:
        want["held_item"] = tables.item(item_id).name if item_id else None
    if friendship is not None:
        want["friendship"] = friendship
    bad = {k: (out["after"][k], v) for k, v in want.items() if out["after"][k] != v}
    if bad:
        raise DevError(f"verification failed (read, wanted): {bad}", out)
    return out


def add_party_mon(client, profile, tables, from_slot: int, *, personality: int | None = None) -> dict:
    """Copy party member ``from_slot`` (0-based) into the first empty party slot outside a battle: same species, level,
    moves and OT; a new personality (random with the same nature, or ``personality`` of that nature; never one already in the party
    or the PC), the substructs re-encrypted in its order and key, the checksum rewritten, the nickname set to the
    species name; then gPlayerPartyCount is raised by one and the copy decoded back to verify."""
    import random
    from pipeline.rom.charmap import encode_text
    from pipeline.state.pokemon import NICKNAME_MAX, PARTY_MON_SIZE, SUBSTRUCT_ORDER, Mon, decode_party_mon
    from pipeline.state.storage import read_storage
    s = profile.symbols
    if "gPlayerParty" not in s or "gPlayerPartyCount" not in s:
        raise DevError("the party is not discovered (nuz discover)")
    _outside_battle(client, profile)
    n = client.read(s["gPlayerPartyCount"].addr, 1)[0]
    if n >= 6:
        raise DevError("the party is already full")
    if not 0 <= from_slot < n:
        raise DevError(f"party slot is 0..{n - 1}")
    base = s["gPlayerParty"].addr
    party = [client.read(base + i * PARTY_STRIDE, PARTY_MON_SIZE) for i in range(n)]
    raw = bytearray(party[from_slot])
    mon = decode_party_mon(bytes(raw), profile.layout)
    if not isinstance(mon, Mon):
        raise DevError(f"party slot {from_slot} is empty or fails its checksum")
    if mon.held_item and str(getattr(tables.item(mon.held_item), "name", "")).endswith(" Mail"):
        raise DevError(f"party slot {from_slot} holds Mail: the copy would share its mail slot; take the Mail first")
    used = {struct.unpack_from("<I", r)[0] for r in party}
    boxes = read_storage(client, profile, None)["boxes"]
    if isinstance(boxes, list):        # an undiscovered PC cannot be checked; a random 32-bit value will not collide
        used |= {b["mon"].personality for box in boxes for b in box["mons"] if isinstance(b["mon"], Mon)}
    if personality is None:
        p = mon.personality
        while p in used or p % 25 != mon.personality % 25:     # same nature: the copied stats stay right
            p = random.getrandbits(32)
    elif not 0 <= personality <= 0xFFFFFFFF or personality in used:
        raise DevError(f"personality {personality:#x} is not a u32 or is already in the party or the PC")
    elif personality % 25 != mon.personality % 25:     # the copied stats are the source nature's
        raise DevError(f"personality {personality:#x} has nature {personality % 25}, the source's is "
                       f"{mon.personality % 25}: give one with the same personality % 25")
    else:
        p = personality
    try:
        name = encode_text(tables.species(mon.species).name)[:-1][:NICKNAME_MAX[profile.layout]]
    except ValueError as e:
        raise DevError(f"the species name cannot be a nickname: {e}")

    old = struct.unpack("<12I", raw[32:80])
    data = struct.pack("<12I", *[w ^ mon.personality ^ mon.ot_id for w in old])
    subs = {c: data[12 * i:12 * i + 12] for i, c in enumerate(SUBSTRUCT_ORDER[mon.personality % 24])}
    order = SUBSTRUCT_ORDER[p % 24]
    data = bytearray(b"".join(subs[c] for c in order))
    if profile.layout == "expansion":   # 1.9.3 nickname11 (G+4 bits 21-28) and nickname12 (G+0xA bits 6-13)
        g = 12 * order.index("G")
        n11, n12 = (name[10], name[11] if len(name) > 11 else 0xFF) if len(name) > 10 else (0, 0)
        struct.pack_into("<I", data, g + 4, struct.unpack_from("<I", data, g + 4)[0] & ~(0xFF << 21) | n11 << 21)
        struct.pack_into("<H", data, g + 10, struct.unpack_from("<H", data, g + 10)[0] & ~(0xFF << 6) | n12 << 6)
    struct.pack_into("<I", raw, 0, p)
    raw[8:18] = name[:10].ljust(10, b"\xff")
    struct.pack_into("<H", raw, 0x1C, sum(struct.unpack("<24H", data)) & 0xFFFF)
    raw[32:80] = struct.pack("<12I", *[w ^ p ^ mon.ot_id for w in struct.unpack("<12I", data)])
    a = base + n * PARTY_STRIDE
    client.write(a, bytes(raw))
    client.write(s["gPlayerPartyCount"].addr, bytes([n + 1]))
    got = decode_party_mon(client.read(a, PARTY_MON_SIZE), profile.layout)
    out = {"slot": n, "copy_of": from_slot, "personality": p,
           "note": "a test-run copy: the rules engine may log it as a gift; checks ignore that"}
    if not isinstance(got, Mon) or (got.species, got.level, got.personality) != (mon.species, mon.level, p) \
            or client.read(s["gPlayerPartyCount"].addr, 1)[0] != n + 1:
        raise DevError(f"verification failed: slot {n} reads {got}", out)
    out["after"] = {"species": tables.species(got.species).name, "nickname": got.nickname, **_mon_view(got, tables)}
    return out


def _flags_at(client, profile) -> tuple[int, int]:
    """(address, flag count) of the live SaveBlock1 flags array (the SaveBlock moves between sessions)."""
    s = profile.symbols
    if "sb1.flags" not in s or "gSaveBlock1Ptr" not in s:
        raise DevError("flags are not discovered (nuz discover --only flags)")
    sb1 = struct.unpack("<I", client.read(s["gSaveBlock1Ptr"].addr, 4))[0]
    return sb1 + s["sb1.flags"].addr, 8 * s["sb1.flags"].size


def _set_flags(client, profile, want: dict[int, bool]) -> tuple[dict, dict]:
    _outside_battle(client, profile)
    base, count = _flags_at(client, profile)
    for f in want:
        if not 0 <= f < count:
            raise DevError(f"flag {f} is outside the flags read (0..{count - 1})")

    def bits():
        return {f: bool(client.read(base + f // 8, 1)[0] >> (f % 8) & 1) for f in want}
    before = bits()
    for f, on in want.items():
        b = client.read(base + f // 8, 1)[0]
        client.write(base + f // 8, bytes([b | 1 << f % 8 if on else b & ~(1 << f % 8)]))
    after = bits()
    if after != want:
        raise DevError(f"verification failed: flags read {after}, wrote {want}", {"before": before, "after": after})
    return before, after


def set_flag(client, profile, flag: int, on: bool) -> dict:
    before, after = _set_flags(client, profile, {flag: on})
    return {"flag": flag, "before": before[flag], "after": after[flag]}


def set_var(client, profile, var: int, value: int) -> dict:
    """One game variable: the u16 at SaveBlock1 + sb1.vars + 2 * (var - VARS_START). Special vars (0x8000 up) live
    outside SaveBlock1 and are refused with every var past the profile's sb1.vars array."""
    from pipeline.state.reader import VARS_START
    s = profile.symbols
    if "sb1.vars" not in s or "gSaveBlock1Ptr" not in s:
        raise DevError("no sb1.vars symbol in the profile (nuz extract <rom> --only vars)")
    end = VARS_START + s["sb1.vars"].size // 2
    if not VARS_START <= var < end:
        raise DevError(f"var {var:#x} is outside the saved vars ({VARS_START:#x}..{end - 1:#x})")
    if not 0 <= value <= 0xFFFF:
        raise DevError("a var value is 0..65535")
    _outside_battle(client, profile)
    a = struct.unpack("<I", client.read(s["gSaveBlock1Ptr"].addr, 4))[0] + s["sb1.vars"].addr + 2 * (var - VARS_START)
    old = struct.unpack("<H", client.read(a, 2))[0]
    client.write(a, struct.pack("<H", value))
    new = struct.unpack("<H", client.read(a, 2))[0]
    out = {"var": var, "old": old, "new": new}
    if new != value:
        raise DevError(f"verification failed: var {var:#x} reads {new}, wrote {value}", out)
    return out


def set_badges(client, profile, count: int) -> dict:
    """Own the first ``count`` badges and none of the rest (mechanics.badge_flags, in badge order)."""
    from pipeline.state.reader import _engine_badge_flags
    bf = (profile.mechanics or {}).get("badge_flags") or _engine_badge_flags(profile)
    if not bf:
        raise DevError("badge flags are not discovered (nuz discover --only flags)")
    if not 0 <= count <= len(bf):
        raise DevError(f"badge count is 0..{len(bf)}")
    before, after = _set_flags(client, profile, {f: i < count for i, f in enumerate(bf)})
    return {"before": [i + 1 for i, f in enumerate(bf) if before[f]], "after": [i + 1 for i, f in enumerate(bf) if after[f]]}


WARP_ID_NONE = -1
LOAD_FRAMES = 600
WARP_SETTLE_FRAMES = 240


def warp(client, profile, map_group: int, map_num: int, x: int, y: int, size: tuple[int, int] | None = None) -> dict:
    """Put the player on tile (x, y) of map (group, num) through the game's own map load.

    The game warps with WarpIntoMap() then SetMainCallback2(CB2_LoadMap) (expansion 1.9.3 field_screen_effect.c).
    WarpIntoMap with warpId WARP_ID_NONE only copies the destination into SaveBlock1 ``location`` and ``pos``; this
    writes those two, then gMain's callback1/callback2 as NULL/CB2_LoadMap (``mode_signatures["load_map"]``, found by
    `nuz discover --only load_map`), and CB2_LoadMap loads the map, its objects and the player like any warp.
    Skipped: gLastUsedWarp (not in the profile), which only steers the next warp's transition and Dive.
    ``size`` is the map's (width, height) to bounds-check (x, y); the CLI reads it from the ROM.
    """
    s, sig = profile.symbols, profile.mode_signatures
    need = [n for n in ("gSaveBlock1Ptr", "sb1.location", "sb1.pos", "gMain") if n not in s]
    need += [f"mode_signatures.{n}" for n in ("overworld", "load_map") if n not in sig]
    if need:
        raise DevError(f"warp needs {', '.join(need)} (nuz discover --only load_map, at a door)")
    groups = ((profile.rom_tables or {}).get("map_groups") or {}).get("groups")
    if not groups or not 0 <= map_group < len(groups) or not 0 <= map_num < groups[map_group]:
        raise DevError(f"no map {map_group}.{map_num} in the ROM's map groups")
    w, h = size or (0x7FFF, 0x7FFF)
    if not (0 <= x < w and 0 <= y < h):
        raise DevError(f"tile ({x}, {y}) is off map {map_group}.{map_num} ({w}x{h})")
    _outside_battle(client, profile)
    gm = s["gMain"].addr
    if struct.unpack("<I", client.read(gm + 4, 4))[0] != sig["overworld"]:
        raise DevError("not on the overworld")
    lock = s.get("sLockFieldControls")
    if lock is not None and client.read(lock.addr, 1)[0]:
        raise DevError("field controls are locked (a script, a menu or a message is running)")

    def where():
        sb1 = struct.unpack("<I", client.read(s["gSaveBlock1Ptr"].addr, 4))[0]
        g, n, _, lx, ly = struct.unpack("<bbbxhh", client.read(sb1 + s["sb1.location"].addr, 8))
        px, py = struct.unpack("<hh", client.read(sb1 + s["sb1.pos"].addr, 4))
        return sb1, {"map": [g, n], "pos": [px, py]}
    sb1, before = where()
    client.write(sb1 + s["sb1.location"].addr, struct.pack("<bbbxhh", map_group, map_num, WARP_ID_NONE, x, y))
    client.write(sb1 + s["sb1.pos"].addr, struct.pack("<hh", x, y))
    client.write(gm, struct.pack("<II", 0, sig["load_map"]))   # one write: no CB1_Overworld frame in between
    out = {"before": before, "after": None}
    # The field also settles: right after the load the lock is still set and get_state reads mode dialogue (live,
    # about 20 frames). Wait for callback2 overworld and the lock clear, bounded; nothing is pressed.
    frames = loaded = 0
    while frames < LOAD_FRAMES:
        client.advance(4)
        frames += 4
        cb1, cb2 = struct.unpack("<II", client.read(gm, 8))
        loaded = cb1 and cb2 == sig["overworld"]     # only CB2_LoadMap2's end sets callback1 again (CB1_Overworld)
        free = lock is None or not client.read(lock.addr, 1)[0]
        if loaded and (free or frames >= WARP_SETTLE_FRAMES):
            break
    if not loaded:
        raise DevError(f"the map load did not return to the overworld within {LOAD_FRAMES} frames", out)
    if free:
        out.update(settled=True, settle_frames=frames)
    else:
        out.update(settled=False, warning=f"the map load did not finish in {WARP_SETTLE_FRAMES} frames: get_state "
                                          "may read mode dialogue for a moment")
    out["after"] = where()[1]                  # the SaveBlocks move on a map load: re-read the pointer
    if out["after"] != {"map": [map_group, map_num], "pos": [x, y]}:
        raise DevError(f"verification failed: the player is at {out['after']}", out)
    return out


def map_size(rom_id: str, profile, map_group: int, map_num: int) -> tuple[int, int] | None:
    """(width, height) of a map from the ROM's map header, or None when the map is not in the ROM."""
    from pipeline.launch.launch import find_rom
    from pipeline.rom.extract.maps import list_maps
    from pipeline.world.mapdata import MAP_HEADER_SIZE, decode_map_header, map_format
    from pipeline.world.rom_image import RomImage
    rom = RomImage(find_rom(rom_id))
    info = next((m for m in list_maps(rom, profile) if (m.group, m.num) == (map_group, map_num)), None)
    if info is None:
        return None
    md = decode_map_header(rom, rom.bytes_at(info.header_addr, MAP_HEADER_SIZE), map_format(profile))
    return md.width, md.height


def load_species(rom_id: str) -> dict:
    return json.loads((paths.rom_dir(rom_id) / "extracted" / "species.json").read_text())


CHEAT_ARGS = ("item", "qty", "amount", "slot", "move", "level", "exp", "exp_to_next", "hp", "status", "friendship", "flag",
              "on", "count", "map_group", "map_num", "x", "y", "from_slot", "personality", "var", "value")


def cheat(run, client, profile, what: str, a: dict) -> dict:
    """Run the `nuz dev` cheat ``what`` (its subcommand name; ``a``: its arguments by the CLI's names) on the test run
    ``run`` (from require_test_run) and log it. A DevError is a refusal; a write that happened is logged either way."""
    rom_id = run.rom_id
    try:
        try:
            if what == "give-item":
                out = give_item(client, profile, load_items(rom_id), a["item"], a.get("qty", 1))
            elif what == "remove-item":
                out = remove_item(client, profile, load_items(rom_id), a["item"], a.get("qty"))
            elif what == "set-money":
                out = set_money(client, profile, a["amount"])
            elif what == "set-party-mon":
                out = set_party_mon(client, profile, load_tables(rom_id, profile), a["slot"], level=a.get("level"),
                                    exp=a.get("exp"), exp_to_next=a.get("exp_to_next"), hp=a.get("hp"),
                                    status=a.get("status"), moves=a.get("move"), held_item=a.get("item"),
                                    species=load_species(rom_id), friendship=a.get("friendship"))
            elif what == "add-party-mon":
                out = add_party_mon(client, profile, load_tables(rom_id, profile), a["from_slot"],
                                    personality=a.get("personality"))
            elif what == "set-flag":
                out = set_flag(client, profile, a["flag"], a["on"] in (True, "on"))
            elif what == "set-var":
                out = set_var(client, profile, a["var"], a["value"])
            elif what == "set-badges":
                out = set_badges(client, profile, a["count"])
            elif what == "warp":
                size = map_size(rom_id, profile, a["map_group"], a["map_num"])
                if size is None:
                    raise DevError(f"no map {a['map_group']}.{a['map_num']} in the ROM")
                out = warp(client, profile, a["map_group"], a["map_num"], a["x"], a["y"], size)
            elif what == "heal-party":
                out = heal_party(client, profile, dead_personalities(run))
            else:
                raise DevError(f"unknown cheat {what!r}")
        except DevError:
            raise
        except Exception as e:      # e.g. a bridge failure after a write: the cheat may have landed, so log it
            log_cheat(run, what, {**a, "verified": False, "error": f"{type(e).__name__}: {e}", "maybe_written": True})
            raise
    except DevError as e:
        if e.data is not None:      # the write happened: it is still on record
            log_cheat(run, what, {**e.data, "verified": False, "error": str(e)})
        raise
    out["event"] = log_cheat(run, what, out)
    return out
