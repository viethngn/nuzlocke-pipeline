"""PC storage (``struct PokemonStorage``): find it in RAM from evidence, read boxes live.

Layout (pokeemerald / expansion): ``u8 currentBox``, padding to 4, ``BoxPokemon boxes[N][per_box]``,
``u8 boxNames[N][9]``, ``u8 boxWallpapers[N]``. A BoxPokemon is the first 80 bytes of a party
Pokemon: it carries no level, HP or stats, so those are computed here from experience (growth
rate), base stats, IVs, EVs and nature.
"""

from __future__ import annotations

import struct
from dataclasses import replace

from pipeline.rom.charmap import REPLACEMENT, decode_text
from pipeline.state.pokemon import Mon, decode_party_mon
from pipeline.state.slots import is_number

NOT_DISCOVERED = "not_discovered"
NAME_LEN = 9                         # boxNames[i]: 8 characters + terminator
MIN_BOXES = 8                        # a run of fewer name-shaped entries is not box names
MON_SIZES = (80, 100)                # BoxPokemon is 80; 100 is only a fallback candidate
BOXES_OFFS = (4, 1, 2, 3)            # byte offset of boxes[0]: u8 currentBox, then u32 alignment
MAX_PER_BOX = 60
MAX_DIST = 0x20000                   # storage pointer to its names, at most
GROWTH = ("medium_fast", "erratic", "fluctuating", "medium_slow", "fast", "slow")
# expansion 1.9.3 src/pokemon.c sCompressedStatuses, as STATUS1 values: none, sleep 1-5 turns, poison, burn,
# freeze, paralysis, toxic, frostbite. A nibble past the table is none (UncompressStatus).
COMPRESSED_STATUS = (0, 1, 2, 3, 4, 5, 1 << 3, 1 << 4, 1 << 5, 1 << 6, 1 << 7, 1 << 12)


# -- level and stats ----------------------------------------------------------------------
def exp_for_level(n: int, rate: str) -> int:
    """Experience at which level ``n`` starts (the game's gExperienceTables)."""
    c = n ** 3
    if rate == "medium_fast":
        v = c
    elif rate == "erratic":
        if n <= 50:
            v = c * (100 - n) // 50
        elif n <= 68:
            v = c * (150 - n) // 100
        elif n <= 98:
            v = c * ((1911 - 10 * n) // 3) // 500
        else:
            v = c * (160 - n) // 100
    elif rate == "fluctuating":
        if n <= 15:
            v = c * (24 + (n + 1) // 3) // 50
        elif n <= 35:
            v = c * (n + 14) // 50
        else:
            v = c * (n // 2 + 32) // 50
    elif rate == "medium_slow":
        v = 6 * c // 5 - 15 * n * n + 100 * n - 140
    elif rate == "fast":
        v = 4 * c // 5
    elif rate == "slow":
        v = 5 * c // 4
    else:
        raise ValueError(f"unknown growth rate {rate!r}")
    return max(v, 0) if n > 1 else 0


def exp_to_next(level: int, exp: int, rate: str) -> int:
    """Experience a Pokémon at ``level`` with ``exp`` still needs for the next level (the EXP shown by `team`)."""
    return max(0, exp_for_level(level + 1, rate) - exp)


def level_from_exp(exp: int, rate: str) -> int:
    lv = 1
    for n in range(2, 101):
        if exp >= exp_for_level(n, rate):
            lv = n
        else:
            break
    return lv


def calc_stats(base: dict, ivs: dict, evs: dict, level: int, nature: int) -> dict:
    """{hp, atk, def, spe, spa, spd}; ``nature`` is personality % 25 (raised = n // 5, lowered = n % 5
    over atk, def, spe, spa, spd). A base HP of 1 is Shedinja's fixed 1."""
    hp = 1 if base["hp"] == 1 else (2 * base["hp"] + ivs["hp"] + evs["hp"] // 4) * level // 100 + level + 10
    order = ("atk", "def", "spe", "spa", "spd")
    up, down = nature // 5, nature % 5
    out = {"hp": hp}
    for i, k in enumerate(order):
        v = (2 * base[k] + ivs[k] + evs[k] // 4) * level // 100 + 5
        if up != down:
            v = v * 11 // 10 if i == up else v * 9 // 10 if i == down else v
        out[k] = v
    return out


# -- boxed Pokemon ------------------------------------------------------------------------
def decode_box_mon(raw: bytes, layout: str, species: dict | None) -> Mon | dict | None:
    """A BoxPokemon (>= 80 bytes) as a Mon with level, stats and HP computed. Expansion keeps damage and
    status in the box (``hpLost``, ``compressedStatus``; BoxMonToMon gives hp = maxHP - hpLost on withdrawal);
    vanilla heals on deposit, so its boxed Pokemon are full and healthy. None for an empty slot,
    ``{"bad_checksum": True}`` for a bad one; a Mon with level, HP and max HP None (unknown) and no stats
    when ``species`` has no record of it."""
    mon = decode_party_mon(raw[:80].ljust(100, b"\0"), layout)
    if not isinstance(mon, Mon):
        return mon
    rec = (species or {}).get(str(mon.species))
    lost = status = 0
    if layout == "expansion":   # u16 0x1E: hpLost bits 0-13; byte 0x1B: compressedStatus bits 4-7
        lost = struct.unpack_from("<H", raw, 0x1E)[0] & 0x3FFF
        n = raw[0x1B] >> 4
        status = COMPRESSED_STATUS[n] if n < len(COMPRESSED_STATUS) else 0
    if not rec or "growth_rate" not in rec or "base" not in rec:
        return replace(mon, level=None, hp=None, max_hp=None, stats={}, status=status)
    level = level_from_exp(mon.exp, rec["growth_rate"])
    s = calc_stats(rec["base"], mon.ivs, mon.evs, level, mon.nature)
    hp = s.pop("hp")
    return replace(mon, level=level, hp=max(0, hp - lost), max_hp=hp, stats=s, status=status)


# -- discovery (pure, on RAM snapshots) -----------------------------------------------------
def _text_bytes() -> frozenset[int]:
    return frozenset(b for b in range(0x100)
                     if b not in (0xFF, 0xFE, 0xFA, 0xFB, 0xFC, 0xFD, 0xF7, 0xF8, 0xF9)
                     and REPLACEMENT not in decode_text(bytes([b, 0xFF])))


_TEXT = _text_bytes()


def name_shaped(e: bytes) -> bool:
    """A 9-byte entry that is game text: 1-8 characters (not all spaces), then 0xFF."""
    t = e.find(b"\xff")
    return 1 <= t <= 8 and all(b in _TEXT for b in e[:t]) and any(b != 0 for b in e[:t])


def name_runs(data: bytes) -> list[tuple[int, int]]:
    """[(offset, entries)] of every maximal run of >= MIN_BOXES consecutive name-shaped entries."""
    ok = bytearray(len(data))
    for o in range(len(data) - NAME_LEN + 1):
        if data[o] in _TEXT and 0xFF in data[o + 1:o + NAME_LEN] and name_shaped(data[o:o + NAME_LEN]):
            ok[o] = 1
    runs = []
    for o in range(len(data)):
        if ok[o] and not (o >= NAME_LEN and ok[o - NAME_LEN]):
            n = 1
            while o + n * NAME_LEN < len(ok) and ok[o + n * NAME_LEN]:
                n += 1
            if n >= MIN_BOXES:
                runs.append((o, n))
    return runs


def _slots(base: int, boxes: int, per_box: int, mon_size: int, blob: bytes, layout: str) -> tuple[int, int]:
    """(slots that decode, non-empty slots that fail their checksum) over the whole storage."""
    good = bad = 0
    for i in range(boxes * per_box):
        raw = blob[i * mon_size:(i + 1) * mon_size]
        if len(raw) < 80 or not any(raw):
            continue
        m = decode_party_mon(raw[:80].ljust(100, b"\0"), layout)
        if isinstance(m, Mon):
            good += 1
        elif isinstance(m, dict):
            bad += 1
    return good, bad


def find_storage(snap: dict[int, bytes], layout: str, *, prior: int | None = None) -> list[dict]:
    """Candidates for the storage pointer: one per (pointer address, box-name run) where an IWRAM
    word points at ``names - boxes_off - boxes * per_box * mon_size`` and the byte it points at
    (``currentBox``) is below the box count. Each: {ptr_addr, base, boxes, per_box, mon_size,
    boxes_off, names_off, names, current_box, mons, bad_slots, evidence}. Best first: boxed Pokemon
    that decode, then the prior address, then the vanilla shapes (80-byte mon, offset 4)."""
    ew_base, ew = next((b, d) for b, d in snap.items() if b == 0x02000000)
    iw_base, iw = next((b, d) for b, d in snap.items() if b == 0x03000000)
    out: list[dict] = []
    runs = name_runs(ew)
    words = [(iw_base + o, struct.unpack_from("<I", iw, o)[0]) for o in range(0, len(iw) - 3, 4)]
    for off, total in runs:
        for k in range(0, total - MIN_BOXES + 1):          # the run may start inside a longer one
            boxes, start = total - k, ew_base + off + NAME_LEN * k
            for ptr_addr, p in words:
                dist = start - p
                if not (ew_base <= p < ew_base + len(ew)) or not 0 < dist <= MAX_DIST:
                    continue
                for boxes_off in BOXES_OFFS:
                    area = dist - boxes_off
                    if area <= 0 or area % boxes:
                        continue
                    for mon_size in MON_SIZES:
                        if area // boxes % mon_size or not 1 <= area // boxes // mon_size <= MAX_PER_BOX:
                            continue
                        per_box = area // boxes // mon_size
                        cur = ew[p - ew_base]
                        if cur >= boxes:
                            continue
                        blob = ew[p - ew_base + boxes_off:p - ew_base + boxes_off + area]
                        good, bad = _slots(p, boxes, per_box, mon_size, blob, layout)
                        names = [decode_text(ew[start - ew_base + NAME_LEN * i:start - ew_base + NAME_LEN * (i + 1)])
                                 for i in range(boxes)]
                        out.append({
                            "ptr_addr": ptr_addr, "base": p, "boxes": boxes, "per_box": per_box,
                            "mon_size": mon_size, "boxes_off": boxes_off, "names_off": dist,
                            "names": names, "current_box": cur, "mons": good, "bad_slots": bad,
                            "evidence": [
                                f"IWRAM 0x{ptr_addr:08X} holds 0x{p:08X}; {boxes} box names ({names[0]!r}..{names[-1]!r}) "
                                f"decode as game text at +0x{dist:X}",
                                f"currentBox byte = {cur} < {boxes} boxes",
                                f"names_off 0x{dist:X} = boxes_off {boxes_off} + {boxes} boxes * {per_box} slots * "
                                f"{mon_size} bytes",
                                (f"{good} boxed Pokemon decode with a valid checksum at that size, {bad} fail"
                                 if good or bad else
                                 f"no boxed Pokemon in this save: slot size {mon_size} follows from the name position "
                                 f"(+ the 80-byte BoxPokemon prior), not a checksum")]})
    seen, uniq = set(), []
    for c in out:
        key = (c["ptr_addr"], c["boxes"], c["per_box"], c["mon_size"], c["boxes_off"])
        if key not in seen:
            seen.add(key)
            uniq.append(c)

    def rank(c):
        return (-(c["mons"] > 0 and c["bad_slots"] == 0), c["bad_slots"] > 0, c["ptr_addr"] != prior,
                c["mon_size"] != 80, c["boxes_off"] != 4, -c["boxes"])
    for c in uniq:
        c["rank"] = rank(c)
    return sorted(uniq, key=lambda c: c["rank"])


# -- live reader ----------------------------------------------------------------------------
def read_storage(client, profile, species: dict | None) -> dict:
    """{current_box, boxes: [{index, name, mons: [{slot, mon: Mon | {bad_checksum: True}}]}]}; only
    occupied slots are listed. The storage pointer is read on every call (it moves between sessions).
    ``species`` is extracted/species.json (base stats + growth_rate give boxed Pokemon a level and stats)."""
    sy = profile.symbols
    lay = (profile.layouts or {}).get("Storage")
    if "gPokemonStoragePtr" not in sy or not lay:
        return {"current_box": NOT_DISCOVERED, "boxes": NOT_DISCOVERED}
    boxes, per_box, size = lay["boxes"], lay["per_box"], lay["mon_size"]
    boxes_off = lay.get("boxes_off", lay["names_off"] - boxes * per_box * size)
    p = struct.unpack("<I", client.read(sy["gPokemonStoragePtr"].addr, 4))[0]
    blob = client.read(p, lay["names_off"] + NAME_LEN * boxes)
    out = {"current_box": blob[0], "boxes": []}
    for b in range(boxes):
        mons = []
        for s in range(per_box):
            o = boxes_off + (b * per_box + s) * size
            mon = decode_box_mon(blob[o:o + size], profile.layout, species)
            if mon is not None:
                mons.append({"slot": s, "mon": mon})
        n = lay["names_off"] + NAME_LEN * b
        out["boxes"].append({"index": b, "name": decode_text(blob[n:n + NAME_LEN]), "mons": mons})
    return out


def box_index(storage: dict, box) -> int | None:
    """0-based index of ``box`` in a ``read_storage`` result: a 1-based number (int or digits) or a unique box name
    (case and spacing ignored). None when out of range, ambiguous or unknown. The rules engine's graveyard check and the
    PC tools both use this, so they always mean the same box."""
    boxes = storage["boxes"]
    if isinstance(box, bool):
        return None
    if isinstance(box, int) or is_number(box):
        i = int(box) - 1
        return i if 0 <= i < len(boxes) else None
    want = " ".join(str(box).lower().split())
    hits = [b["index"] for b in boxes if " ".join(b["name"].lower().split()) == want]
    return hits[0] if len(hits) == 1 else None
