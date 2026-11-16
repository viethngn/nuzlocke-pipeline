"""RAM -> GameState reader. At most two bridge round trips per read_state."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Literal

from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.profile import Profile, ProfileError, require
from pipeline.state.pokemon import PARTY_MON_SIZE, Mon, decode_party_mon

Mode = Literal["overworld", "battle", "unknown"]
ROM_BASE = 0x08000000
EWRAM_START, EWRAM_END = 0x02000000, 0x02040000
PARTY_BYTES = 6 * PARTY_MON_SIZE


@dataclass
class GameState:
    frame: int
    mode: Mode
    map_group: int
    map_num: int
    x: int
    y: int
    party: list = field(default_factory=list)
    enemy_party: list | None = None
    player_name: str = ""

    def summary(self) -> dict:
        return {
            "frame": self.frame,
            "mode": self.mode,
            "map": [self.map_group, self.map_num],
            "pos": [self.x, self.y],
            "player": self.player_name,
            "party": [_mon_summary(m) for m in self.party],
            "enemy": None
            if self.enemy_party is None
            else [_mon_summary(m) for m in self.enemy_party],
        }


def _mon_summary(m) -> dict:
    if isinstance(m, dict):
        return {"bad_checksum": True}
    return {
        "nick": m.nickname,
        "species": m.species,
        "lv": m.level,
        "hp": f"{m.hp}/{m.max_hp}",
        "status": m.status,
    }


def _decode_slots(raw: bytes, count: int, layout: str, *, stop_at_empty: bool) -> list:
    out: list = []
    for i in range(count):
        mon = decode_party_mon(raw[i * PARTY_MON_SIZE : (i + 1) * PARTY_MON_SIZE], layout)
        if mon is None:
            if stop_at_empty:
                break
            continue
        out.append(mon)
    return out


def _optional(p: Profile, name: str):
    sym = p.symbols.get(name)
    return sym if sym is not None and sym.evidence else None


def read_state(c: EmuClient, p: Profile) -> GameState:
    sb1_ptr = require(p, "gSaveBlock1Ptr")
    party_cnt = require(p, "gPlayerPartyCount")
    party = require(p, "gPlayerParty")
    gmain = require(p, "gMain")
    pos = require(p, "sb1.pos")
    loc = require(p, "sb1.location")
    sb2_ptr = _optional(p, "gSaveBlock2Ptr")
    name_sym = _optional(p, "sb2.playerName") if sb2_ptr else None
    enemy = _optional(p, "gEnemyParty")

    # Round trip 1: all fixed addresses.
    ranges = [
        (sb1_ptr.addr, 4),
        (sb2_ptr.addr if sb2_ptr else sb1_ptr.addr, 4),
        (party_cnt.addr, 1),
        (party.addr, PARTY_BYTES),
        (gmain.addr, 8),
    ]
    if enemy:
        ranges.append((enemy.addr, PARTY_BYTES))
    res = c.read_many(ranges)
    sb1_base = struct.unpack("<I", res[0])[0]
    sb2_base = struct.unpack("<I", res[1])[0] if sb2_ptr else 0
    count = res[2][0]
    party_raw = res[3]
    callback2 = struct.unpack_from("<I", res[4], 4)[0]
    enemy_raw = res[5] if enemy else None

    mode: Mode = "unknown"
    for name in ("overworld", "battle"):
        if p.mode_signatures.get(name) == callback2:
            mode = name  # type: ignore[assignment]
            break
    if count > 6:
        count = 0
        mode = "unknown"

    if not EWRAM_START <= sb1_base <= EWRAM_END - 8:
        # Garbage SaveBlock1 pointer (title screen / mid-load): nothing pointer-relative is valid.
        return GameState(frame=0, mode="unknown", map_group=0, map_num=0, x=0, y=0, party=[])

    # Round trip 2: pointer-relative reads (plus the frame counter, in the same trip).
    ranges2 = [(sb1_base + pos.addr, 4), (sb1_base + loc.addr, 2)]
    if name_sym:
        ranges2.append((sb2_base + name_sym.addr, 8))
    results = c.batch([("ping", {}), ("read_ranges", {"ranges": [[a, n] for a, n in ranges2]})])
    frame = int(results[0]["frame"])
    res2 = [bytes.fromhex(h) for h in results[1]]
    x, y = struct.unpack("<HH", res2[0])
    map_group, map_num = res2[1][0], res2[1][1]
    player = decode_text(res2[2]) if name_sym else ""

    mons = _decode_slots(party_raw, count, p.layout, stop_at_empty=False)
    enemy_mons = None
    if mode == "battle" and enemy_raw is not None:
        enemy_mons = _decode_slots(enemy_raw, 6, p.layout, stop_at_empty=True)

    return GameState(
        frame=frame, mode=mode, map_group=map_group, map_num=map_num, x=x, y=y,
        party=mons, enemy_party=enemy_mons, player_name=player,
    )


def check_rom(c: EmuClient, p: Profile) -> None:
    fp = p.fingerprint
    if not fp or "offset" not in fp or "hex" not in fp:
        raise ProfileError(f"profile {p.rom_id} has no fingerprint")
    want = bytes.fromhex(fp["hex"])
    got = c.read_many([(ROM_BASE + int(fp["offset"]), len(want))])[0]
    if got != want:
        raise ProfileError(f"loaded ROM does not match profile {p.rom_id}")
