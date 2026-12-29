"""Discovery hook for the conditions tracker's RAM homes (D-063/D-065).

While battling, the actor snapshots a window of EWRAM around `gBattleMons` at every battle text it
observes. When the tracker reports a start line whose RAM home is unknown ("was seeded!", "Spikes were
scattered..."), the snapshot before and the one after that text are queued as one pair: in memory, and
in `runs/<run-id>/discovery_queue.jsonl` when the actor knows a run directory.

`nuz discover <rom> --only conditions` (`step_conditions`) later runs `resolve_pairs` over the queued pairs
and records a symbol when exactly one candidate fits: an aligned word in which the one bit the text
implies flipped on and nothing else in that word changed (Leech Seed: but for the seeder's battler id, COMPANIONS), that
overlaps no symbol the profile knows, and that a second pair backs. Per-battler arrays (`gStatuses3`) are
checked at base + 4 * battler (you = 0, foe = 1), so the candidate array is the same for every pair.
`gBattleWeather` is found from weather start lines ("It started to rain!"): the one u16 that took exactly one
bit of that weather (`mechanics.weather_bits`). Timers and counters (`gDisableStructs`, `gSideTimers`,
`gFieldTimers`) need value pairs that a text line does not pin down; they stay pending.

The bit values are priors copied from the expansion header at tag expansion/1.9.3 (not verified against
this ROM unless the profile says so): a wrong prior gives no unique candidate and the item stays pending.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

from pipeline.battle.mechanics import WEATHER_BITS, weather_bits

QUEUE_NAME = "discovery_queue.jsonl"
PER_ITEM_CAP = 3
WINDOW_BEFORE, WINDOW_AFTER = 0x200, 0x1800     # bytes around gBattleMons that the actor snapshots

# STATUS3_* bits of gStatuses3[battler] (u32 per battler); pokeemerald-expansion include/constants/battle.h at tag
# expansion/1.9.3, lines 157-184 (bit 31 is STATUS3_SKY_DROPPED, line 186). leech_seed is verified on Seaglass.
STATUS3_PRIORS = {
    "leech_seed": 1 << 2, "minimize": 1 << 8, "charge": 1 << 9, "ingrain": 1 << 10, "imprison": 1 << 13,
    "gastro_acid": 1 << 16, "embargo": 1 << 17, "smack_down": 1 << 21, "telekinesis": 1 << 23,
    "miracle_eye": 1 << 25, "magnet_rise": 1 << 26, "heal_block": 1 << 27, "aqua_ring": 1 << 28,
    "laser_focus": 1 << 29,
}
# bits the engine sets in the same word with an item's own: bits 0-1 hold the battler that gets the seeded one's HP
# (1.9.3 and pret STATUS3_LEECHSEED_BATTLER), so a seed from battler 1 writes 5, not 4
COMPANIONS = {"leech_seed": 0b11}
# SIDE_STATUS_* bits of gSideStatuses[side] (u16 or u32 per side) for the hazards the text announces; same header, line 229.
SIDE_PRIORS = {"spikes": 1 << 4}
# STATUS_FIELD_* bits of gFieldStatuses (one u32); same header, lines 255-266.
FIELD_PRIORS = {"magic_room": 1 << 0, "wonder_room": 1 << 2, "mud_sport": 1 << 3, "water_sport": 1 << 4,
                "gravity": 1 << 5, "ion_deluge": 1 << 10, "fairy_lock": 1 << 11}
# vanilla pret pokeemerald include/constants/battle.h: STATUS3_* at lines 158-177 (Mud Sport and Water Sport are per
# battler, 1 << 16 and 1 << 17; the Gen 4+ statuses do not exist), SIDE_STATUS_SPIKES 1 << 4 (line 213), no gFieldStatuses
VANILLA_STATUS3_PRIORS = {"leech_seed": 1 << 2, "minimize": 1 << 8, "charge": 1 << 9, "ingrain": 1 << 10,
                          "imprison": 1 << 13, "mud_sport": 1 << 16, "water_sport": 1 << 17}
# per engine, the groups that differ from the priors above (None: the symbol is gone). 1.15.2 (exp1152 and hns
# include/constants/battle.h:357-367): SIDE_STATUS bit 4 is TAILWIND and Spikes left the side statuses (enum Hazards);
# gStatuses3 and gDisableStructs are gone (no reference in either tree), their facts are BattlePokemon volatiles
# (battle/state.py VOLATILES_FIELDS)
ENGINE_PRIORS = {"pokeemerald-expansion 1.15.2": {"gStatuses3": None, "gDisableStructs": None,
                                                  "gSideStatuses": {"tailwind": 1 << 4}}}
GONE = "not on this engine: its facts are read from the BattlePokemon volatiles"


def gone(profile, sym: str) -> bool:
    """True when the profile's engine has no `sym` (ENGINE_PRIORS)."""
    return ENGINE_PRIORS.get((getattr(profile, "mechanics", None) or {}).get("engine"), {}).get(sym, 0) is None


def wanted(profile, event: dict) -> bool:
    """False for a start event no symbol of this engine can be found from: a volatile where gStatuses3 is gone (the
    BattlePokemon volatiles read it, conditions.apply_ram), a side status outside the engine's gSideStatuses priors."""
    if event.get("kind") == "vol":
        return not gone(profile, "gStatuses3")
    side = ENGINE_PRIORS.get((getattr(profile, "mechanics", None) or {}).get("engine"), {}).get("gSideStatuses")
    return event.get("kind") != "side" or side is None or event.get("name") in side


PENDING_TIMERS = ("gDisableStructs", "gSideTimers", "gFieldTimers")


class DiscoveryQueue:
    """Snapshot pairs waiting for `nuz discover --only conditions`."""

    def __init__(self, run_dir: Path | str | None = None, cap: int = PER_ITEM_CAP) -> None:
        self.run_dir = Path(run_dir) if run_dir else None
        self.cap = cap
        self.pairs: list[dict] = []

    def add(self, event: dict, text: str, base: int, before: bytes, after: bytes) -> bool:
        item = event["name"]
        if sum(1 for p in self.pairs if p["item"] == item) >= self.cap:
            return False
        rec = {"item": item, "side": event.get("side"), "kind": event.get("kind"), "text": text,
               "base": base, "before": before.hex(), "after": after.hex()}
        self.pairs.append(rec)
        if self.run_dir is not None:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            with open(self.run_dir / QUEUE_NAME, "a") as f:
                f.write(json.dumps(rec) + "\n")
        return True

    def wants(self, item: str) -> bool:
        return sum(1 for p in self.pairs if p["item"] == item) < self.cap

    @staticmethod
    def load(path: Path | str) -> list[dict]:
        """Pairs from a run dir (or a queue file)."""
        p = Path(path)
        p = p / QUEUE_NAME if p.is_dir() else p
        if not p.exists():
            return []
        return [json.loads(ln) for ln in p.read_text().splitlines() if ln.strip()]


def _flips(pair: dict, mask: int, size: int) -> list[int]:
    """Absolute addresses of aligned `size`-byte words where exactly `mask` flipped on (COMPANIONS may change with it)."""
    before, after = bytes.fromhex(pair["before"]), bytes.fromhex(pair["after"])
    n = min(len(before), len(after)) // size
    fmt = {2: "H", 4: "I"}[size]
    b = struct.unpack_from(f"<{n}{fmt}", before)
    a = struct.unpack_from(f"<{n}{fmt}", after)
    m, free = mask & ((1 << (8 * size)) - 1), COMPANIONS.get(pair["item"], 0)
    return [pair["base"] + i * size for i in range(n) if (a[i] ^ b[i]) & ~free == m and a[i] & m]


def _array_candidates(pairs: list[dict], priors: dict, sizes: tuple, per: str) -> tuple[set, str | None]:
    """Candidate (base address, element size) shared by every pair. per: "battler" | "side" | "single"."""
    common: set | None = None
    for p in pairs:
        idx = {"you": 0, "foe": 1}.get(p.get("side"), 0) if per != "single" else 0
        found: set = set()
        for size in sizes:
            for addr in _flips(p, priors[p["item"]], size):
                found.add((addr - idx * size, size))
        common = found if common is None else common & found
    return common or set(), None


def _overlaps(profile, sym: str, addr: int, size: int) -> bool:
    """True when another symbol of the profile holds one of these bytes."""
    return any(s != sym and x.addr < addr + size and addr < x.addr + (x.size or 1)
               for s, x in (getattr(profile, "symbols", None) or {}).items())


def _unchanged(p: dict, addr: int, size: int) -> bool:
    """True when the pair's window holds these bytes and they are the same before and after."""
    i, before, after = addr - p["base"], bytes.fromhex(p["before"]), bytes.fromhex(p["after"])
    return 0 <= i and i + size <= min(len(before), len(after)) and before[i:i + size] == after[i:i + size]


def _u16s(p: dict) -> tuple[tuple, tuple]:
    before, after = bytes.fromhex(p["before"]), bytes.fromhex(p["after"])
    n = min(len(before), len(after)) // 2
    return struct.unpack_from(f"<{n}H", before), struct.unpack_from(f"<{n}H", after)


def _weather(pairs: list[dict], pending: dict, bits: dict = WEATHER_BITS) -> dict:
    """gBattleWeather from weather start lines: the one aligned u16 that went from no weather (or another weather)
    to exactly one bit of the announced weather in every weather pair, and stayed unchanged in every other queued
    pair (at least one: a lone 0 -> 1 flip is too common to trust)."""
    mine = [p for p in pairs if p["item"].startswith("weather_")]
    if not mine:
        pending["gBattleWeather"] = "no queued pair for it yet (play a battle where a move or ability starts weather)"
        return {}
    any_w = sum(1 << b for b in bits)
    common: set | None = None
    for p in mine:
        want = sum(1 << b for b, n in bits.items() if f"weather_{n}" == p["item"])
        b, a = _u16s(p)
        found = {p["base"] + 2 * i for i in range(len(a))
                 if a[i] & want and a[i] & (a[i] - 1) == 0 and a[i] & ~want == 0
                 and b[i] & want == 0 and b[i] & ~any_w == 0}
        common = found if common is None else common & found
    calm: dict = {}                      # candidate -> non-weather pairs in which it stayed unchanged
    for p in (p for p in pairs if not p["item"].startswith("weather_")):
        b, a = _u16s(p)
        for addr in set(common):
            i = (addr - p["base"]) // 2
            if not 0 <= i < len(a):
                continue
            if a[i] == b[i]:
                calm[addr] = calm.get(addr, 0) + 1
            elif (a[i] | b[i]) & ~any_w:
                common.discard(addr)
            # else weather word to weather word (a weather end, say): no evidence either way
    if common and len(common) == 1 and calm.get(addr := next(iter(common))):
        return {"gBattleWeather": {"addr": addr, "size": 2, "evidence": [
            f"{len(mine)} queued pair(s): {sorted({p['item'] for p in mine})} set exactly one of its B_WEATHER_* "
            f"bits in this u16 (mechanics.weather_bits; vanilla: the profile's weather_bits); unchanged in {calm[addr]} other pair(s)"]}}
    pending["gBattleWeather"] = (f"{len(common or ())} candidates from {len(mine)} weather pair(s)"
                                 + ("" if len(common or ()) != 1 else "; no other queued pair shows it unchanged yet"))
    return {}


def resolve_pairs(pairs: list[dict], profile=None) -> dict:
    """Symbols that the queued pairs pin down: {"gStatuses3": {"addr", "size", "evidence"}, ...,
    "pending": {symbol: why}}. Ambiguous or unsupported items stay in `pending`. A vanilla-layout `profile` takes
    pret's bits, and its mechanics.weather_bits (pret's, seeded by `nuz tables`) for the weather."""
    out: dict = {"pending": {}}
    vanilla = getattr(profile, "layout", None) == "vanilla"
    wb = vanilla and (getattr(profile, "mechanics", None) or {}).get("weather_bits")
    over = ENGINE_PRIORS.get((getattr(profile, "mechanics", None) or {}).get("engine"), {})
    groups = (("gStatuses3", over.get("gStatuses3", VANILLA_STATUS3_PRIORS if vanilla else STATUS3_PRIORS), (4,),
               "battler", 16),
              ("gSideStatuses", over.get("gSideStatuses", SIDE_PRIORS), (2, 4), "side", None))
    if not vanilla:
        groups += (("gFieldStatuses", FIELD_PRIORS, (4,), "single", 4),)
    for sym, priors, sizes, per, total in groups:
        if priors is None:
            out["pending"][sym] = GONE
            continue
        mine = [p for p in pairs if p["item"] in priors]
        if not mine:
            out["pending"][sym] = "no queued pair for it yet (play a battle that shows its start text)"
            continue
        cands, _ = _array_candidates(mine, priors, sizes, per)
        cands = {(a, s) for a, s in cands if not _overlaps(profile, sym, a, total or 2 * s)}
        addr, size = next(iter(cands)) if len(cands) == 1 else (0, 0)
        calm = sum(_unchanged(p, addr, total or 2 * size) for p in pairs if p["item"] not in priors) if size else 0
        if size and (len(mine) > 1 or calm):
            out[sym] = {"addr": addr, "size": total or 2 * size,
                        "evidence": [f"{len(mine)} queued pair(s): exactly bit(s) "
                                     f"{sorted({p['item'] for p in mine})} flipped on at the implied index; "
                                     f"unchanged in {calm} other pair(s)"]}
        elif size:           # a counter passes through a lone bit too often (Seaglass's gPauseCounterBattle did)
            out["pending"][sym] = f"0x{addr:08X} fits one pair only; needs another pair that agrees or leaves it unchanged"
        else:
            out["pending"][sym] = (f"{len(cands)} candidates from {len(mine)} pair(s)"
                                   + (f": {', '.join(f'0x{a:08X}/{s}' for a, s in sorted(cands)[:4])}" if cands else ""))
    out.update(_weather(pairs, out["pending"], {int(b): n for b, n in wb.items()} if wb else weather_bits(profile)))
    for sym in PENDING_TIMERS:
        out["pending"][sym] = GONE if gone(profile, sym) else \
            "timers/counters: a text line does not pin their value; needs value pairs"
    return out


def step_conditions(c, ask, out, files: list[Path] | None = None, profile=None) -> bool:
    """`nuz discover <rom> --only conditions`: resolve the queued pairs into symbols (clear cases only)."""
    pairs: list[dict] = []
    for f in files or []:
        pairs += DiscoveryQueue.load(f)
    if not pairs:
        out.pending["conditions"] = "no discovery_queue.jsonl pairs yet (play battles first; the actor queues them)"
        return False
    res = resolve_pairs(pairs, profile)
    ok = False
    for sym, info in res.items():
        if sym == "pending":
            continue
        out.add(sym, info["addr"], info["size"], *info["evidence"])
        out.pending.pop(f"conditions.{sym}", None)
        ok = True
    for sym, why in res["pending"].items():
        if sym not in out.symbols:
            out.pending[f"conditions.{sym}"] = why
    return ok
