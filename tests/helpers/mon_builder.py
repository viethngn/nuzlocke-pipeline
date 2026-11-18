"""Test-only encoder for the 100-byte party Pokemon struct.

Deliberately independent of pipeline.state.pokemon: bit packing is done with
explicit shifts and its own substructure permutation (computed from the known
Gen 3 rule, not copied from the decoder's table).
"""

from __future__ import annotations

import itertools
import struct

from pipeline.rom.charmap import encode_text

# Gen 3 rule: permutations of GAEM in lexicographic order of the *letters
# G<A<E<M*, indexed by personality % 24.
_PERMS = ["".join(p) for p in itertools.permutations("GAEM")]


def build_party_mon(
    *,
    layout: str = "vanilla",
    personality: int = 0x12345678,
    ot_id: int = 0x0001_0002,
    nickname: str = "RALTS",
    species: int = 280,
    held_item: int = 0,
    exp: int = 125,
    moves=(33, 45, 0, 0),
    pp=(35, 40, 0, 0),
    evs=(0, 0, 0, 0, 0, 0),  # hp, atk, def, spe, spa, spd
    ivs=(10, 11, 12, 13, 14, 15),  # hp, atk, def, spe, spa, spd
    ability_slot: int = 0,
    is_egg: bool = False,
    level: int = 5,
    hp: int = 20,
    max_hp: int = 20,
    stats=(11, 10, 12, 13, 9),  # atk, def, spe, spa, spd
    status: int = 0,
    friendship: int = 70,
    checksum_override: int | None = None,
    hidden_nature_modifier: int = 0,   # expansion BoxPokemon byte 0x12 bits 3-7
    shiny_modifier: int = 0,           # expansion BoxPokemon u16 0x1E bit 14
    nickname11: int | None = None,     # expansion growth u32 G+4 bits 21-28 (default: the name's 11th byte, else 0)
    nickname12: int | None = None,     # expansion growth u16 G+0xA bits 6-13 (default: the name's 12th byte, else 0)
) -> bytes:
    exp_ = exp
    full = encode_text(nickname)[:-1]
    if nickname11 is None:
        nickname11 = full[10] if len(full) > 10 else 0
    if nickname12 is None:
        nickname12 = (full[11] if len(full) > 11 else 0xFF) if len(full) > 10 else 0
    if layout == "vanilla":
        g = struct.pack("<HHIBBH", species, held_item, exp_, 0, friendship, 0)
        a = struct.pack("<4H4B", *moves, *pp)
    elif layout == "expansion":
        g = struct.pack(
            "<HHIBBH",
            species & 0x7FF,
            held_item & 0x3FF,
            exp_ & 0x1FFFFF | (nickname11 & 0xFF) << 21,
            0,
            friendship,
            (nickname12 & 0xFF) << 6,
        )
        a = struct.pack("<4H4B", *[m & 0x7FF for m in moves], *[p & 0x7F for p in pp])
    else:
        raise ValueError(layout)
    e = bytes(evs) + bytes(6)
    ivword = 0
    for i, v in enumerate(ivs):
        ivword |= (v & 31) << (5 * i)
    ivword |= int(is_egg) << 30
    if layout == "vanilla":
        ivword |= (ability_slot & 1) << 31
        ribbons = 0
    else:
        ribbons = (ability_slot & 3) << 29
    m = struct.pack("<BBHII", 0, 0, 0, ivword, ribbons)
    subs = {"G": g, "A": a, "E": e, "M": m}
    assert all(len(v) == 12 for v in subs.values())
    plain = b"".join(subs[c] for c in _PERMS[personality % 24])
    checksum = sum(struct.unpack("<24H", plain)) & 0xFFFF
    if checksum_override is not None:
        checksum = checksum_override
    key = personality ^ ot_id
    enc = b"".join(
        struct.pack("<I", w ^ key) for w in struct.unpack("<12I", plain)
    )
    name = encode_text(nickname)[:10].ljust(10, b"\xff")
    head = struct.pack("<II", personality, ot_id) + name + bytes([2 | (hidden_nature_modifier & 31) << 3, 2]) + bytes(7) + bytes(1)
    head += struct.pack("<HH", checksum, (shiny_modifier & 1) << 14)
    assert len(head) == 32
    tail = struct.pack("<IBBH", status, level, 0, hp) + struct.pack("<H", max_hp)
    tail += struct.pack("<5H", *stats)
    out = head + enc + tail
    assert len(out) == 100, len(out)
    return out
