"""RAM -> BattleState reader. At most two bridge round trips per read_battle."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.profile import Profile, require
from pipeline.rom.tables import CATEGORIES, RomTables, type_list, type_name
from pipeline.state.pokemon import PARTY_MON_SIZE as PARTY_MON_BYTES   # personality is a mon's first u32
from pipeline.state.pokemon import decode_party_mon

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
    personality: int | None = None
    friendship: int | None = None       # None when the profile's BattlePokemon layout has no `friendship` offset
    moves_from_party: bool = False      # gBattleMons read no moves: `moves` are the party mon's (doubles)


def _field() -> dict:
    return {"weather": None, "side": {"you": {}, "foe": {}}, "terrain": None,
            "trick_room": None, "known": False}


@dataclass
class BattleState:
    is_trainer: bool | None
    player: BattleMon
    foe: BattleMon
    field: dict = field(default_factory=_field)
    conditions: object | None = None     # pipeline.battle.conditions.Conditions, set by the actor
    allies: dict | None = None           # doubles: {"you": player's partner, "foe": foe's partner} (alive or None)
    badges: list | None = None           # badge numbers owned that may boost here, set by the actor; None = unread
    bystanders: list | None = None       # doubles: the living battlers other than `player` and `foe`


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


# status2 layout (expansion include/constants/battle.h; D-054). (name, shift, width): multi-bit
# fields are counters (confusion/uproar/bide/lock-confuse turns) or the 4-bit infatuation mask.
STATUS2_FIELDS = (
    ("confusion_turns", 0, 3), ("flinched", 3, 1), ("uproar_turns", 4, 3), ("torment", 7, 1),
    ("bide_turns", 8, 2), ("lock_confuse_turns", 10, 2), ("multiple_turns", 12, 1), ("wrapped", 13, 1),
    ("powder", 14, 1), ("infatuated", 16, 4), ("defense_curl", 20, 1), ("transformed", 21, 1),
    ("recharge", 22, 1), ("rage", 23, 1), ("substitute", 24, 1), ("destiny_bond", 25, 1),
    ("cant_escape", 26, 1), ("nightmare", 27, 1), ("cursed", 28, 1), ("foresight", 29, 1),
    ("dragon_cheer", 30, 1), ("focus_energy", 31, 1),
)
# vanilla pret pokeemerald include/constants/battle.h:129-155: wrapped is a 3-bit turn count, no powder or dragon cheer,
# focus energy 20, defense curl 30, torment 31 (bit 7 unused)
VANILLA_STATUS2_FIELDS = (
    ("confusion_turns", 0, 3), ("flinched", 3, 1), ("uproar_turns", 4, 3), ("bide_turns", 8, 2),
    ("lock_confuse_turns", 10, 2), ("multiple_turns", 12, 1), ("wrapped", 13, 3), ("infatuated", 16, 4),
    ("focus_energy", 20, 1), ("transformed", 21, 1), ("recharge", 22, 1), ("rage", 23, 1), ("substitute", 24, 1),
    ("destiny_bond", 25, 1), ("cant_escape", 26, 1), ("nightmare", 27, 1), ("cursed", 28, 1), ("foresight", 29, 1),
    ("defense_curl", 30, 1), ("torment", 31, 1),
)
STATUS2_COUNTERS = {"rollout_timer", "confusion_turns", "uproar_turns", "bide_turns", "lock_confuse_turns", "perish_timer",
                    "used_moves"}
# 1.15.2 replaced status2 with struct Volatiles (exp1152 and hns include/pokemon.h:327, include/constants/battle.h:178):
# decode_volatile key -> its member, whose [byte, bit, width] is in the layout's `volatiles`. recharge and charge are
# timers there (> 0 = on: hns src/battle_util.c:396, 6635). The 1.9.3 gStatuses3 facts (condition_discovery
# STATUS3_PRIORS) live here too; every STATUS3 prior has its member.
# hns include/constants/battle.h:315-322 enum SemiInvulnerableState; the Sky Drop target gets it (hns
# src/battle_move_resolution.c:1552) and cannot escape (src/battle_util.c:5109 CanBattlerEscape)
STATE_SKY_DROP = 5
VOLATILES_FIELDS = (
    ("confusion_turns", "confusionTurns"), ("flinched", "flinched"), ("uproar_turns", "uproarTurns"),
    ("torment", "torment"), ("bide_turns", "bideTurns"), ("lock_confuse_turns", "rampageTurns"),
    # rollout_timer: its landed uses in a row (hns src/battle_move_resolution.c:3968 SetSameMoveTurnValues)
    ("rollout_timer", "rolloutTimer"), ("multiple_turns", "multipleTurns"), ("wrapped", "wrapped"), ("powder", "powder"), ("infatuated", "infatuation"),
    ("defense_curl", "defenseCurl"), ("transformed", "transformed"), ("recharge", "rechargeTimer"), ("rage", "rage"),
    ("substitute", "substitute"), ("destiny_bond", "destinyBond"), ("cant_escape", "escapePrevention"),
    ("nightmare", "nightmare"), ("cursed", "cursed"), ("foresight", "foresight"), ("dragon_cheer", "dragonCheer"),
    ("focus_energy", "focusEnergy"),
    ("leech_seed", "leechSeed"), ("minimize", "minimize"), ("charge", "chargeTimer"), ("ingrain", "root"),
    ("imprison", "imprison"), ("gastro_acid", "gastroAcid"), ("embargo", "embargo"), ("smack_down", "smackDown"),
    ("telekinesis", "telekinesis"), ("miracle_eye", "miracleEye"), ("magnet_rise", "magnetRise"),
    ("heal_block", "healBlock"), ("aqua_ring", "aquaRing"), ("laser_focus", "laserFocus"),
    ("glaive_rush", "glaiveRush"),     # hns src/battle_util.c:7481 GetGlaiveRushModifier (preview_conditions.other_chain)
    # the conditions tracker's text-only volatiles (conditions.DISCOVERABLE_VOL), on while the member is set or its
    # timer runs (hns src/battle_end_turn.c:704 taunt, :738 encore, :766 disable, :867 yawn, :926 perish, :61 Throat
    # Chop; src/battle_util.c:1704 encore); perish_timer is perishSongTimer, the count the next end of turn prints (:928)
    ("taunt", "tauntTimer"), ("encore", "encoreTimer"), ("disable", "disableTimer"), ("drowsy", "yawn"),
    ("perish", "perishSong"), ("perish_timer", "perishSongTimer"), ("salt_cure", "saltCure"),
    ("syrup_bomb", "syrupBomb"), ("octolock", "octolock"), ("throat_chop", "throatChopTimer"),
    ("power_trick", "powerTrick"), ("tar_shot", "tarShot"), ("no_retreat", "noRetreat"),
    ("used_moves", "usedMoves"),       # a bit per move slot used since it came in (mechanics.last_resort)
)


def decode_volatile(status2: int, vanilla: bool = False, spec: dict | None = None) -> dict:
    """Every status2 bit: counters stay ints, flags become bools (`infatuated` = any of the 4 bits). `vanilla`: the
    pret pokeemerald layout (RomTables.vanilla). `spec`: a layout's `volatiles` bitfields; `status2` is then the
    whole Volatiles block as one little-endian int (VOLATILES_FIELDS)."""
    out: dict = {}
    fields = ((n, 8 * spec[m][0] + spec[m][1], spec[m][2]) for n, m in VOLATILES_FIELDS) if spec else \
        VANILLA_STATUS2_FIELDS if vanilla else STATUS2_FIELDS
    for name, shift, width in fields:
        v = (status2 >> shift) & ((1 << width) - 1)
        out[name] = v if name in STATUS2_COUNTERS else bool(v)
    if spec:      # Sky Drop's target holds semiInvulnerable STATE_SKY_DROP (gStatuses3 SKY_DROPPED on 1.9.3)
        b, bit, w = spec["semiInvulnerable"]
        out["sky_dropped"] = status2 >> (8 * b + bit) & ((1 << w) - 1) == STATE_SKY_DROP
    return out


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
    vanilla = getattr(tables, "vanilla", False)
    vspec = getattr(tables, "from_layout", False) and tables._L.get("volatiles")    # 1.15.2: struct Volatiles
    # vanilla BattlePokemon (pret include/pokemon.h:278-280): u8 ability, then types[2] and an unused byte (reads 0 =
    # Normal there); expansion: u16 ability and a third type slot
    types = list(dict.fromkeys(type_list(tables, raw[lay["types"]:lay["types"] + (2 if vanilla else 3)])))
    ability = u8("ability") if vanilla else u16("ability")
    stages = raw[lay["statStages"] : lay["statStages"] + 8]
    boosts = {k: stages[i + 1] - 6 for i, k in enumerate(BOOST_KEYS)}
    moves = []
    for i in range(4):
        mid = struct.unpack_from("<H", raw, lay["moves"] + 2 * i)[0]
        if mid == 0:        # the game packs moves: a gap is a read mid-update, and index i must stay slot i (391)
            break
        moves.append(move_entry(tables, mid, raw[lay["pp"] + i]))
    item_id = u16("item")
    ivs_raw = u32("ivs")
    personality = u32("personality")
    return BattleMon(
        species_id=species_id, name=sp.name, level=u8("level"), hp=u16("hp"),
        max_hp=u16("maxHP"), status=decode_status(u32("status1")), types=types,
        ability=tables.ability(ability).name if ability else "",
        stats={"atk": u16("attack"), "def": u16("defense"), "spe": u16("speed"),
               "spa": u16("spAttack"), "spd": u16("spDefense")},
        boosts=boosts, moves=moves,
        volatile=decode_volatile(int.from_bytes(raw[lay["status2"]:lay["status2"] + vspec["size"]], "little"),
                                 spec=vspec) if vspec else decode_volatile(u32("status2"), vanilla),
        item=tables.item(item_id).name if item_id else None,
        gender=_gender(personality, sp.gender_ratio),
        nature=NATURES[personality % 25],   # BattlePokemon has no Mint modifier: the actor overlays the party mon's
        ivs={k: (ivs_raw >> (5 * i)) & 31 for i, k in enumerate(IV_KEYS)},
        nickname=decode_text(raw[lay["nickname"] : lay["nickname"] + 12]), personality=personality,
        friendship=u8("friendship") if "friendship" in lay else None,
    )


def move_entry(tables: RomTables, mid: int, pp: int) -> dict:
    """A battler's move as the preview holds it."""
    m = tables.move(mid)
    return {"id": mid, "name": m.name, "pp": pp, "type": type_name(tables, m.type),
            "category": CATEGORIES.get(m.category, "Status"), "power": m.power, "accuracy": m.accuracy}


TURN_COUNTER = "gBattleResults.battleTurnCounter"     # u8, found by `nuz discover --only battle_turn`


def read_turn_counter(c: EmuClient, p: Profile) -> int | None:
    """The game's own battle turn counter (0 on turn 1, +1 as each turn passes, before the next action menu); None
    when the profile has no verified symbol or the read fails."""
    sym = (getattr(p, "symbols", None) or {}).get(TURN_COUNTER)
    if sym is None or not sym.evidence:
        return None
    try:
        return c.read(sym.addr, 1)[0]
    except Exception:  # noqa: BLE001 - unread: the caller keeps its old behaviour
        return None


def read_battle(c: EmuClient, p: Profile, tables: RomTables,
                *, was_in_battle: bool = False) -> BattleState | None:
    """Current battle state, or None outside battle. The phase, cursors and text come from `screen.read_screen`.

    After a battle the game returns to the overworld callback: with `was_in_battle=True` that yields the stale
    battlers on vanilla pokeemerald only. Expansion 1.9.3 sets every `gBattleMons[i].species` to SPECIES_NONE in
    `HandleEndTurn_FinishBattle` (D-138), so there the overworld read is always None.
    """
    gmain = require(p, "gMain")
    bm = require(p, "gBattleMons")
    flags_sym = p.symbols.get("gBattleTypeFlags")
    lay = p.layouts["BattlePokemon"]
    stride = int(p.layouts["BattlePokemon.stride"])

    ranges = [(gmain.addr, 8), (bm.addr, 2 * stride)]
    has_flags = bool(flags_sym and flags_sym.evidence)
    if has_flags:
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
    is_trainer = bool(struct.unpack("<I", res[2])[0] & BATTLE_TYPE_TRAINER) if has_flags else None
    return BattleState(is_trainer=is_trainer, player=player, foe=foe)



@dataclass
class FieldState:
    """All four battlers of a double or partner battle (index = battler id = B_POSITION_*)."""
    format: str
    is_trainer: bool | None
    battlers: list            # BattleMon | None per battler
    party_slots: list         # live gPlayerParty index of battlers 0 and 2 (by personality); None otherwise
    two_opponents: bool
    field: dict = field(default_factory=_field)
    conditions: object | None = None
    badges: list | None = None           # as BattleState.badges

    def empty(self, b: int) -> bool:
        m = self.battlers[b]
        return m is None or m.hp == 0

    def alive(self) -> set[int]:
        return {b for b in range(4) if not self.empty(b)}

    def pair(self, you: int, foe: int) -> BattleState:
        """Battlers `you` and `foe` as a single battle. The field's (and tracked conditions') "you"/"foe" sides are
        each battler's own side (both ours when `foe` is our ally). Per-battler volatiles come from RAM only: the
        battle text names a side, not a battler. `conditions` is always set."""
        from dataclasses import replace

        from pipeline.battle.conditions import battler_streak, conditions_from_state   # conditions -> field; state stays a leaf
        def sides(d: dict) -> dict:
            return {"you": d.get("foe" if you & 1 else "you") or {}, "foe": d.get("foe" if foe & 1 else "you") or {}}
        f = dict(self.field or {})
        f["side"] = sides(f.get("side") or {})
        st = BattleState(is_trainer=self.is_trainer, player=self.battlers[you], foe=self.battlers[foe], field=f,
                         allies={k: None if self.empty(b ^ 2) else self.battlers[b ^ 2]
                                 for k, b in (("you", you), ("foe", foe))},
                         bystanders=[self.battlers[b] for b in sorted(self.alive() - {you, foe})], badges=self.badges)
        st.conditions = conditions_from_state(st)
        tc = self.conditions
        if tc is not None:
            st.conditions = replace(st.conditions, turn=tc.turn, side=sides(tc.side), field=dict(tc.field),
                                    weather=tc.weather, terrain=tc.terrain, trick_room=tc.trick_room,
                                    notes=list(tc.notes), hits=getattr(tc, "hits", None))
            def name(m):
                return m and (getattr(m, "nickname", None) or m.name)
            chains = {k: battler_streak(tc, "foe" if b & 1 else "you", name(self.battlers[b]),
                                        not self.empty(b ^ 2) and name(self.battlers[b ^ 2]) == name(self.battlers[b]))
                      for k, b in (("you", you), ("foe", foe))}
            st.conditions.streak = {k: v[0] for k, v in chains.items()}
            st.conditions.streak_why = {k: v[1] for k, v in chains.items()}
        return st

    def rows(self) -> list[dict]:
        from pipeline.battle.seats import POSITIONS, seat   # seats -> screen -> state: import here
        out = []
        for b, m in enumerate(self.battlers):
            row = {"pos": POSITIONS[b], "seat": seat(b, self.format)}
            if m is not None:
                row.update(name=m.nickname, species=m.name, level=m.level, hp=f"{m.hp}/{m.max_hp}",
                           status=m.status["name"])
            if not b & 1:
                row["party_slot"] = self.party_slots[b]
            if self.empty(b):
                row["empty"] = True
            out.append(row)
        return out


def read_battlers(c: EmuClient, p: Profile, tables: RomTables) -> list:
    """BattleMon | None by battler id (a foe's is odd), of a battle of any format; [] outside one or unread."""
    try:
        if (fs := read_field(c, p, tables)) is not None:
            return fs.battlers
        bs = read_battle(c, p, tables)
    except Exception:  # noqa: BLE001 - unread: the caller counts whatever could be on the field
        return []
    return [] if bs is None else [bs.player, bs.foe]


def read_field(c: EmuClient, p: Profile, tables: RomTables,
               *, was_in_battle: bool = False) -> FieldState | None:
    """All four battlers in one read; None outside battle, in a single battle, or when the flags are unread."""
    from pipeline.battle.seats import BATTLE_TYPE_TWO_OPPONENTS, battle_format   # see FieldState.rows
    gmain = require(p, "gMain")
    bm = require(p, "gBattleMons")
    flags_sym = p.symbols.get("gBattleTypeFlags")
    if not (flags_sym and flags_sym.evidence):
        return None
    count_sym = require(p, "gPlayerPartyCount")
    party_sym = require(p, "gPlayerParty")
    lay = p.layouts["BattlePokemon"]
    stride = int(p.layouts["BattlePokemon.stride"])

    res = c.read_many([(gmain.addr, 8), (bm.addr, 4 * stride), (flags_sym.addr, 4),
                       (count_sym.addr, 1), (party_sym.addr, 6 * PARTY_MON_BYTES)])
    callback2 = struct.unpack_from("<I", res[0], 4)[0]
    in_battle = p.mode_signatures.get("battle") == callback2
    ended = p.mode_signatures.get("overworld") == callback2
    if not in_battle and not (ended and was_in_battle):
        return None
    flags = struct.unpack("<I", res[2])[0]
    fmt = battle_format(flags)
    if fmt == "single":
        return None
    battlers = [decode_battle_mon(res[1][i * stride:(i + 1) * stride], lay, tables) for i in range(4)]
    raws = [res[4][i * PARTY_MON_BYTES:(i + 1) * PARTY_MON_BYTES] for i in range(6)]
    # beside a partner: as the party lists do (reader, actor), every filled slot, the count stopping at the first empty one
    raws = [r for r in raws if decode_party_mon(r, p.layout) is not None] if fmt == "partner" else raws[:res[3][0]]
    party_pv = [struct.unpack_from("<I", r, 0)[0] for r in raws]
    slots: list[int | None] = []
    for b, m in enumerate(battlers):
        hit = None if b & 1 or m is None or m.personality not in party_pv else party_pv.index(m.personality)
        slots.append(hit)
    return FieldState(format=fmt, is_trainer=bool(flags & BATTLE_TYPE_TRAINER), battlers=battlers,
                      party_slots=slots, two_opponents=bool(flags & BATTLE_TYPE_TWO_OPPONENTS))
