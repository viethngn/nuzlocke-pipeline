"""Gen 3 party Pokemon struct decoder (vanilla Emerald + pokeemerald-expansion).

Struct Pokemon is 100 bytes:
  0x00 personality u32, 0x04 otId u32, 0x08 nickname[10], 0x12 language,
  0x13 flags, 0x14 otName[7], 0x1B markings, 0x1C checksum u16, 0x1E u16 misc,
  0x20 secure[48] (4 substructs x 12 bytes, XOR-encrypted with personality^otId),
  0x50 status u32, 0x54 level, 0x55 mail, 0x56 hp, 0x58 maxHP,
  0x5A atk, 0x5C def, 0x5E spe, 0x60 spa, 0x62 spd.
The offsets above are identical in expansion 1.9.x; only the bitfields inside
the substructures differ.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from pipeline.rom.charmap import decode_text

EXPANSION_LAYOUT_SOURCE = (
    "rh-hideout/pokeemerald-expansion tag expansion/1.9.3, "
    "include/pokemon.h (struct PokemonSubstruct0..3, struct BoxPokemon)"
)

PARTY_MON_SIZE = 100
FRIENDSHIP_OFF = 9    # growth substruct friendship byte, both layouts (eggCycles while an Egg)

SUBSTRUCT_ORDER = [
    "GAEM", "GAME", "GEAM", "GEMA", "GMAE", "GMEA",
    "AGEM", "AGME", "AEGM", "AEMG", "AMGE", "AMEG",
    "EGAM", "EGMA", "EAGM", "EAMG", "EMGA", "EMAG",
    "MGAE", "MGEA", "MAGE", "MAEG", "MEGA", "MEAG",
]

LAYOUTS = ("vanilla", "expansion")
NICKNAME_MAX = {"vanilla": 10, "expansion": 12}   # characters decode_party_mon reads back per layout


@dataclass
class Mon:
    personality: int
    ot_id: int
    nickname: str
    species: int
    held_item: int
    exp: int
    moves: list[int]
    pp: list[int]
    evs: dict
    ivs: dict
    ability_slot: int
    is_egg: bool
    level: int
    hp: int
    max_hp: int
    stats: dict
    status: int
    shiny: bool
    nature: int
    pp_bonuses: list[int] = field(default_factory=lambda: [0, 0, 0, 0])   # PP Ups used per move (0..3)
    friendship: int | None = None   # None only for a Mon not built by decode_party_mon
    # not a dataclass field: set by read_state where a game setting replaces the species' ability (reader.ABILITY_SETTING)
    ability_name = None


def _decrypt(raw: bytes, personality: int, ot_id: int) -> bytes:
    key = personality ^ ot_id
    words = struct.unpack_from("<12I", raw, 32)
    return struct.pack("<12I", *[w ^ key for w in words])


def _substructs(data: bytes, personality: int) -> dict[str, bytes]:
    order = SUBSTRUCT_ORDER[personality % 24]
    return {c: data[i * 12 : (i + 1) * 12] for i, c in enumerate(order)}


def decode_party_mon(
    raw: bytes, layout: str, *, shiny_threshold: int = 8
) -> Mon | None | dict:
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout {layout!r}")
    if len(raw) < PARTY_MON_SIZE:
        raise ValueError(f"party mon needs {PARTY_MON_SIZE} bytes, got {len(raw)}")
    personality, ot_id = struct.unpack_from("<II", raw, 0)
    checksum = struct.unpack_from("<H", raw, 28)[0]
    data = _decrypt(raw, personality, ot_id)
    subs = _substructs(data, personality)
    g, a, e, m = subs["G"], subs["A"], subs["E"], subs["M"]

    name = raw[8:18]
    if layout == "vanilla":
        species, held = struct.unpack_from("<HH", g, 0)
        exp = struct.unpack_from("<I", g, 4)[0]
    else:
        species = struct.unpack_from("<H", g, 0)[0] & 0x7FF
        held = struct.unpack_from("<H", g, 2)[0] & 0x3FF
        exp = struct.unpack_from("<I", g, 4)[0] & 0x1FFFFF
        # 1.9.3 GetBoxMonData3: nickname11 (G+4 bits 21-28) and nickname12 (G+0xA bits 6-13); both 0 = a 10-char name
        n11, n12 = struct.unpack_from("<I", g, 4)[0] >> 21 & 0xFF, struct.unpack_from("<H", g, 10)[0] >> 6 & 0xFF
        if n11 or n12:
            name += bytes((n11, n12))

    if personality == 0 and species == 0:
        return None
    if sum(struct.unpack("<24H", data)) & 0xFFFF != checksum:
        return {"bad_checksum": True}

    if layout == "vanilla":
        moves = list(struct.unpack_from("<4H", a, 0))
        pp = list(a[8:12])
    else:
        w = struct.unpack_from("<4H", a, 0)
        moves = [x & 0x7FF for x in w]
        pp = [b & 0x7F for b in a[8:12]]

    hp_ev, atk_ev, def_ev, spe_ev, spa_ev, spd_ev = e[0:6]
    evs = dict(hp=hp_ev, atk=atk_ev, **{"def": def_ev}, spe=spe_ev, spa=spa_ev, spd=spd_ev)

    iv_word = struct.unpack_from("<I", m, 4)[0]
    ivs = {
        k: (iv_word >> (5 * i)) & 0x1F
        for i, k in enumerate(["hp", "atk", "def", "spe", "spa", "spd"])
    }
    is_egg = bool((iv_word >> 30) & 1)
    if layout == "vanilla":
        ability_slot = (iv_word >> 31) & 1
    else:
        ability_slot = (struct.unpack_from("<I", m, 8)[0] >> 29) & 3

    status, level = struct.unpack_from("<IB", raw, 80)
    hp, max_hp, atk, dfn, spe, spa, spd = struct.unpack_from("<7H", raw, 86)

    tid, sid = ot_id & 0xFFFF, ot_id >> 16
    shiny = (tid ^ sid ^ (personality >> 16) ^ (personality & 0xFFFF)) < shiny_threshold
    nature = personality % 25
    if layout == "expansion":  # 1.9.3 BoxPokemon: 0x12 bits 3-7 hiddenNatureModifier (Mints), 0x1E bit 14 shinyModifier
        nature ^= raw[0x12] >> 3                       # MON_DATA_HIDDEN_NATURE: the nature stats use
        shiny ^= bool(struct.unpack_from("<H", raw, 0x1E)[0] >> 14 & 1)   # MON_DATA_IS_SHINY

    return Mon(
        personality=personality,
        ot_id=ot_id,
        nickname="Egg" if is_egg else decode_text(name),   # pret names an Egg Japanese タマゴ: junk in the western charmap
        species=species,
        held_item=held,
        exp=exp,
        moves=moves,
        pp=pp,
        evs=evs,
        ivs=ivs,
        ability_slot=ability_slot,
        is_egg=is_egg,
        level=level,
        hp=hp,
        max_hp=max_hp,
        stats=dict(atk=atk, **{"def": dfn}, spe=spe, spa=spa, spd=spd),
        status=status,
        shiny=shiny,
        nature=nature,
        pp_bonuses=[(g[8] >> (2 * i)) & 3 for i in range(4)],   # growth substruct ppBonuses
        friendship=g[FRIENDSHIP_OFF],                           # growth substruct friendship (both layouts)
    )
