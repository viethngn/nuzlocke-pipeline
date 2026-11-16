"""RAM -> BattleState reader. At most two bridge round trips per read_battle."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Literal

from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.profile import Profile, require
from pipeline.rom.tables import CATEGORIES, TYPE_NAMES, RomTables

Phase = Literal["action_menu", "move_menu", "busy", "prompt", "ended"]

MENU_BYTES = 12          # struct Menu: windowId @5
WINDOW_BYTES = 12        # struct Window: bg @0 (0xFF = free)
WINDOW_COUNT = 32
TEXT_BYTES = 0x100
BATTLE_TYPE_TRAINER = 1 << 3

NATURES = [
    "Hardy", "Lonely", "Brave", "Adamant", "Naughty", "Bold", "Docile", "Relaxed", "Impish",
    "Lax", "Timid", "Hasty", "Serious", "Jolly", "Naive", "Modest", "Mild", "Quiet",
    "Bashful", "Rash", "Calm", "Gentle", "Sassy", "Careful", "Quirky",
]
# statStages order (expansion): HP, ATK, DEF, SPEED, SPATK, SPDEF, ACC, EVASION.
BOOST_KEYS = ("atk", "def", "spe", "spa", "spd", "acc", "eva")
IV_KEYS = ("hp", "atk", "def", "spe", "spa", "spd")
STATUS1_PSN, STATUS1_BRN, STATUS1_FRZ, STATUS1_PAR = 1 << 3, 1 << 4, 1 << 5, 1 << 6
STATUS1_TOX, STATUS1_FRB = 1 << 7, 1 << 12


@dataclass
class BattleMon:
    species_id: int
    name: str
    level: int
    hp: int
    max_hp: int
    status: dict
    types: list
    ability: str
    stats: dict
    boosts: dict
    moves: list
    volatile: dict = field(default_factory=dict)
    item: str | None = None
    gender: str | None = None
    nature: str = ""
    ivs: dict = field(default_factory=dict)
    nickname: str = ""


def _field() -> dict:
    return {"weather": None, "side": {"you": {}, "foe": {}}, "terrain": None,
            "trick_room": None, "known": False}


@dataclass
class BattleState:
    phase: Phase
    is_trainer: bool | None
    player: BattleMon
    foe: BattleMon
    action_cursor: int
    move_cursor: int
    text: str
    field: dict = field(default_factory=_field)


def decode_status(status1: int) -> dict:
    sleep = status1 & 7
    if sleep:
        name = "slp"
    elif status1 & STATUS1_TOX:
        name = "tox"
    elif status1 & STATUS1_PSN:
        name = "psn"
    elif status1 & STATUS1_BRN:
        name = "brn"
    elif status1 & STATUS1_FRZ:
        name = "frz"
    elif status1 & STATUS1_PAR:
        name = "par"
    elif status1 & STATUS1_FRB:
        name = "frb"
    else:
        name = None
    return {"name": name, "sleep_turns": sleep,
            "toxic_counter": (status1 >> 8) & 0xF if name == "tox" else 0}


def decode_volatile(status2: int) -> dict:
    return {
        "confusion_turns": status2 & 7,
        "infatuated": bool((status2 >> 16) & 0xF),
        "flinched": bool(status2 & (1 << 3)),
        "recharge": bool(status2 & (1 << 22)),
        "substitute": bool(status2 & (1 << 24)),
        "focus_energy": bool(status2 & (1 << 31)),
    }


def _gender(personality: int, ratio: int) -> str | None:
    if ratio == 255:
        return None
    if ratio == 254:
        return "F"
    if ratio == 0:
        return "M"
    return "F" if (personality & 0xFF) < ratio else "M"


def decode_battle_mon(raw: bytes, lay: dict, tables: RomTables) -> BattleMon | None:
    def u8(k): return raw[lay[k]]
    def u16(k): return struct.unpack_from("<H", raw, lay[k])[0]
    def u32(k): return struct.unpack_from("<I", raw, lay[k])[0]

    species_id = u16("species")
    if species_id == 0:
        return None
    sp = tables.species(species_id)
    types: list[str] = []
    for i in range(3):
        t = raw[lay["types"] + i]
        if t in (0, 10) or t not in TYPE_NAMES or TYPE_NAMES[t] in types:
            continue
        types.append(TYPE_NAMES[t])
    stages = raw[lay["statStages"] : lay["statStages"] + 8]
    boosts = {k: stages[i + 1] - 6 for i, k in enumerate(BOOST_KEYS)}
    moves = []
    for i in range(4):
        mid = struct.unpack_from("<H", raw, lay["moves"] + 2 * i)[0]
        if mid == 0:
            continue
        m = tables.move(mid)
        moves.append({"id": mid, "name": m.name, "pp": raw[lay["pp"] + i],
                      "type": TYPE_NAMES.get(m.type, "???"),
                      "category": CATEGORIES.get(m.category, "Status"),
                      "power": m.power, "accuracy": m.accuracy})
    item_id = u16("item")
    ivs_raw = u32("ivs")
    personality = u32("personality")
    return BattleMon(
        species_id=species_id, name=sp.name, level=u8("level"), hp=u16("hp"),
        max_hp=u16("maxHP"), status=decode_status(u32("status1")), types=types,
        ability=tables.ability(u16("ability")).name if u16("ability") else "",
        stats={"atk": u16("attack"), "def": u16("defense"), "spe": u16("speed"),
               "spa": u16("spAttack"), "spd": u16("spDefense")},
        boosts=boosts, moves=moves, volatile=decode_volatile(u32("status2")),
        item=tables.item(item_id).name if item_id else None,
        gender=_gender(personality, sp.gender_ratio),
        nature=NATURES[personality % 25],
        ivs={k: (ivs_raw >> (5 * i)) & 31 for i, k in enumerate(IV_KEYS)},
        nickname=decode_text(raw[lay["nickname"] : lay["nickname"] + 12]),
    )


def read_battle(c: EmuClient, p: Profile, tables: RomTables,
                *, was_in_battle: bool = False) -> BattleState | None:
    """Current battle state, or None outside battle.

    After a battle the game returns to the overworld callback: with `was_in_battle=True`
    that yields phase "ended" (from the stale RAM), otherwise None.
    """
    gmain = require(p, "gMain")
    bm = require(p, "gBattleMons")
    ctrl = require(p, "gBattlerControllerFuncs")
    act = require(p, "gActionSelectionCursor")
    mov = require(p, "gMoveSelectionCursor")
    text_sym = require(p, "gDisplayedStringBattle")
    menu_sym = p.symbols.get("sMenu")
    win_sym = p.symbols.get("gWindows")
    flags_sym = p.symbols.get("gBattleTypeFlags")
    lay = p.layouts["BattlePokemon"]
    stride = int(p.layouts["BattlePokemon.stride"])

    ranges = [(gmain.addr, 8), (bm.addr, 2 * stride), (ctrl.addr, 4), (act.addr, 1),
              (mov.addr, 1), (text_sym.addr, TEXT_BYTES)]
    has_win = bool(menu_sym and win_sym and menu_sym.evidence and win_sym.evidence)
    if has_win:
        ranges.append((menu_sym.addr, MENU_BYTES))
    if flags_sym and flags_sym.evidence:
        ranges.append((flags_sym.addr, 4))
    res = c.read_many(ranges)
    callback2 = struct.unpack_from("<I", res[0], 4)[0]
    in_battle = p.mode_signatures.get("battle") == callback2
    ended = p.mode_signatures.get("overworld") == callback2
    if not in_battle and not (ended and was_in_battle):
        return None
    player = decode_battle_mon(res[1][:stride], lay, tables)
    foe = decode_battle_mon(res[1][stride : 2 * stride], lay, tables)
    if player is None or foe is None:
        return None

    idx = 6
    menu_raw = res[idx] if has_win else b""
    idx += 1 if has_win else 0
    is_trainer = None
    if flags_sym and flags_sym.evidence:
        is_trainer = bool(struct.unpack("<I", res[idx])[0] & BATTLE_TYPE_TRAINER)

    ctrl0 = struct.unpack("<I", res[2])[0]
    sigs = p.battle_signatures
    phase: Phase
    if ended:
        phase = "ended"
    elif ctrl0 == sigs.get("action_menu"):
        phase = "action_menu"
    elif ctrl0 == sigs.get("move_menu"):
        phase = "move_menu"
    else:
        phase = "busy"
        if has_win and menu_raw[5] < WINDOW_COUNT:
            win = c.read_many([(win_sym.addr + menu_raw[5] * WINDOW_BYTES, WINDOW_BYTES)])[0]
            if win[0] != 0xFF:
                phase = "prompt"
    return BattleState(phase=phase, is_trainer=is_trainer, player=player, foe=foe,
                       action_cursor=res[3][0], move_cursor=res[4][0],
                       text=decode_text(res[5]))
