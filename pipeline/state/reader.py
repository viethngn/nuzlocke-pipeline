"""RAM -> GameState reader. At most two bridge round trips per read_state."""

from __future__ import annotations

import functools
import struct
from dataclasses import dataclass, field
from typing import Literal

from pipeline.battle.screen import PRINTER_ACTIVE, PRINTER_SIZE, printer_state, text_wait_printer
from pipeline.battle.seats import MENU_PARTNER_ROWS, PARTNER_SLOTS, battle_format, partner_slots
from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.profile import Profile, ProfileError, require
from pipeline.state.pokemon import PARTY_MON_SIZE, Mon, decode_party_mon

CAP_SETTING = "gSaveblock3.levelCapSetting"   # the game's own level cap setting, masked; its caps: mechanics exp_cap.game_cap
ABILITY_SETTING = "gSaveblock3.abilitySetting"   # masked: on, mechanics ability_setting.by_species replaces a species' ability slot 0
EXP_SETTING = "gSaveblock3.expSetting"   # a player's exp setting, masked; its factors: mechanics exp_cap.setting_factors
BATTLE_FLAG = "gMain.inBattle"   # a bit set only in a battle (discover --only battle_flag); its mask in the symbol
Mode = Literal["overworld", "battle", "dialogue", "unknown"]
ROM_BASE = 0x08000000
EWRAM_START, EWRAM_END = 0x02000000, 0x02040000
PARTY_BYTES = 6 * PARTY_MON_SIZE
MAP_OFFSET = 7
OBJ_SIZE, OBJ_COUNT = 0x24, 16
OBJ_BYTES = OBJ_SIZE * OBJ_COUNT
FACING_NAMES = {1: "down", 2: "up", 3: "left", 4: "right"}
FOLLOWER_LOCAL_ID = 0xFE
MENU_BYTES = 12          # struct Menu: cursorPos @2, windowId @5
WINDOW_BYTES = 12        # struct Window: bg @0 (0xFF = free)
WINDOW_COUNT = 32
VARS_START = 0x4000      # the engine's first saved variable; 0x8000 and up are the special vars, not in SaveBlock1
REPEL_STEPS_VAR = 0x4021  # VAR_REPEL_STEP_COUNT (pokeemerald, expansion 1.9.3 and 1.15.2): steps left
REPEL_IS_LURE = 0x8000    # its top bit on the expansion (REPEL_LURE_MASK): the steps are a Lure's
TEXT_BYTES = 1000         # gStringVar4's size: a long speech is one string over many pages
BOX_BYTES = 0x1000       # cap on the read of window 0's pixel buffer (Emerald's box: 27x4 tiles = 0xD80)
# 1.9.3 src/match_call.c sMatchCallTextWindow: bg 0, left 1, top 15, 28x4, palette 15, baseBlock 0x200: the whole
# 8-byte template a gWindows entry copies (four other templates share the geometry; this one is in the ROM once)
MATCH_CALL_WINDOW = bytes([0, 1, 15, 28, 4, 15]) + (0x200).to_bytes(2, "little")
# pokenav_match_call_gfx.c sCallMsgBoxWindowTemplate, the same way: the PokéNav's Match Call page, from its first call on
POKENAV_CALL_WINDOW = bytes([1, 1, 12, 28, 4, 1]) + (10).to_bytes(2, "little")
# 1.15.2 field_name_box.c TrySpawnNamebox (the speaker's name over a message or a call): bg, left, top; the width follows the name
NAME_BOX = bytes([0, 2, 13])
CALL_UNREAD = "a phone call is open and its text cannot be read here: `look` shows it"
NO_BOX_NOTE = ("no message text is on screen: the game holds the controls (a door, a fade, a script); `look` shows the "
               "screen")
# 1.15.2 (the engines with sFirstTextPrinter): struct TextPrinter in the linked list, and struct ListMenu in a task's data
LISTED_WINDOW, LISTED_FLAGS, LISTED_STATE = 8, 35, 36   # windowId (its union is word-aligned); the byte of `active`; state
LISTED_ACTIVE, LISTED_WAITS = 0x40, (1, 2, 3)           # RENDER_STATE_WAIT, _CLEAR, _SCROLL_START: a page waits for A
TASK_SIZE, TASK_ACTIVE, TASK_DATA = 40, 4, 8
LIST_NAMES = 32          # entries whose names are read
LIST_NAME_BYTES = 48
SCRIPT_RUNNING = 1       # ScriptContext.mode (script.c SCRIPT_MODE_BYTECODE): also while its last command waits
MATCH_CALL_FILL = 8      # the call clears its window with PIXEL_FILL(8), not 1: a glyph pixel is any colour but 0 and 8


SCREEN_NOTES = {
    "pokenav": "the PokéNav (Pokégear) is open: no tool reads or drives it, a call made from it included. `look` shows it; "
               "press_buttons A turns a call's pages and ends it after the last one, B backs out",
    "mart_list": "a shop's BUY list is open: buy(item, qty) buys from here too (it closes the list first); "
                 "press_buttons B leaves it",
    "choose_party": "the party screen that picks who fights is open: choose_party(slots) picks them, the first leads",
    "bag_choose": "a script opened the bag for you to choose one item from the pocket it shows: use_item(item), without a "
                  "slot, picks it (the script may take it); press_buttons B chooses none",
    "battle_lineup": "both teams are shown before a battle beside a partner; it goes on by itself: "
                     "battle_turn({'advance': true})",
}
# struct PartyMenu's menuType, the low 4 bits of the byte before slotId (gPartyMenuCursor), in vanilla and expansion:
# include/constants/party_menu.h PARTY_MENU_TYPE_CHOOSE_HALF, _MULTI_SHOWCASE
# struct BagPosition: the open bag's location @4 and pocket @5 (FireRed's differs). Bag_ChooseBerry opens it at 4, where A
# picks at once: item_menu.h ITEMMENULOCATION_BERRY_TREE, the same number in Emerald and expansion
BAG_LOCATION, BAG_POCKET, BAG_CHOOSE = 4, 5, 4
PARTY_MENU_KINDS = {4: "choose_party", 5: "battle_lineup"}
MENU_ORDER = ("the party menu is open in a battle and the team order could not be read back: this list is in the menu's "
              "order, so name a Pokémon by its nickname, not its slot")
PARTY_GAP = ("the game is moving a Pokémon in or out of the party right now: this list is incomplete. Whoever is missing is "
             "not known to be gone: read it again once the screen has settled")


@dataclass
class Obj:
    local_id: int
    x: int
    y: int
    elevation: int
    graphics_id: int
    is_follower: bool
    loaded: bool = True     # False: taken from its ROM template, too far away to be loaded (navigator.known_objects)


def decode_objects(raw: bytes) -> tuple[list[Obj], int, str | None]:
    """Return (active non-player objects in map coords, player elevation, player facing; None when not read)."""
    objs: list[Obj] = []
    elevation, facing = 0, None
    for i in range(min(OBJ_COUNT, len(raw) // OBJ_SIZE)):
        o = raw[i * OBJ_SIZE : (i + 1) * OBJ_SIZE]
        flags = struct.unpack_from("<I", o, 0)[0]
        if not flags & 1:
            continue
        elev = o[0x0B] & 0x0F
        if flags & (1 << 16):
            elevation = elev
            facing = FACING_NAMES.get(struct.unpack_from("<H", o, 0x18)[0] & 0x0F)
            continue
        gfx = struct.unpack_from("<H", o, 0x04)[0]
        cx, cy = struct.unpack_from("<hh", o, 0x10)
        local_id = o[0x08]
        objs.append(Obj(local_id, cx - MAP_OFFSET, cy - MAP_OFFSET, elev, gfx,
                        local_id == FOLLOWER_LOCAL_ID))
    return objs, elevation, facing


def player_last_elevation(raw: bytes) -> int | None:
    """The player object's previousElevation (the high nibble beside currentElevation), None without a player object."""
    for i in range(min(OBJ_COUNT, len(raw) // OBJ_SIZE)):
        o = raw[i * OBJ_SIZE : (i + 1) * OBJ_SIZE]
        if struct.unpack_from("<I", o, 0)[0] & (1 | 1 << 16) == (1 | 1 << 16):
            return o[0x0B] >> 4
    return None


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
    elevation: int = 0
    # PlayerGetElevation (the player object's previousElevation, the last other than 0 and 15): what a step trigger
    # compares; None when not read
    last_elevation: int | None = None
    facing: str | None = None      # None when not read: a caller turns first rather than trust it
    objects: list = field(default_factory=list)
    text: str = ""
    prompt_open: bool = False
    cursor: int = 0
    badges: list | None = None     # badge numbers owned (1..8); None when the profile lacks the flags
    money: int | None = None
    flags: bytes = b""             # the SaveBlock1 flags array, b"" when unknown
    battle_format: str | None = None   # single/double/partner in battle; None elsewhere or when the flags are unread
    player_id: int | None = None   # SaveBlock2 playerTrainerId (TID | SID << 16, as a Mon's ot_id); None when unread
    player_gender: str | None = None   # "male" / "female" from SaveBlock2 playerGender; None unread or not 0/1
    box_sig: int | None = None     # hash of window 0's pixels (a new page of the message changes it); None when unread
    screen: str | None = None      # "match_call" while a PokéNav call's window is up (field locked); "title" / "main_menu"
                                   # / "bag_choose" (bag_asks) / "choose_party" / "battle_lineup" (PARTY_MENU_KINDS)
                                   # / "pokenav" / "party_menu" / "mart_list" when the profile's signatures name the screen (mode unknown;
                                   # the party menu inside a battle is mode battle when the profile has gMain.inBattle);
                                   # "start_menu" (mode dialogue: the menu locks the field) set by menus.mark_start_menu
    call_waits: bool = False       # that call's page waits for A (its printer pages, or its message has printed)
    party_order: str = "team"      # "menu": the in-battle party menu is open and the team order could not be put back
                                   # (team_order): `party` is in the menu's battle order, a slot number is ambiguous
    # Not dataclass fields (set by read_state after construction): get_state's asdict output stays as it was, raw bytes
    # being no JSON. dataclasses.replace drops them, which reads as unread (None), never as a wrong value.
    vars = b""                     # the SaveBlock1 vars array (u16 from VARS_START), b"" when the profile has no sb1.vars
    exp_setting = None             # the factor the player's exp setting has now (EXP_SETTING); None when not read
    game_level_cap = None          # the level at which the game itself stops exp now (CAP_SETTING; 100: it is off); None when not read
    ability_overrides = {}         # {species: ability name of slot 0} while the ABILITY_SETTING is on
    trainer_flags_start = None     # profile.mechanics flag_bases.trainer_flags_start; None when absent
    choices = 0                    # prompt_open: how many entries the open list has (0: not read)
    options = None                 # prompt_open: the entries' names, top first; None when they cannot be read
    pc_menu = False                # that list is the PC's own ("Which PC should be accessed?")
    list_menu = False              # that list is a ListMenu (a script's scrolling list), not sMenu's: never the start menu
    party_gap = False              # an empty slot before a filled one, or a member past the count left out: the game is changing the party (PARTY_GAP)
    call_unread = False            # a call's window is up and this profile has nothing that tells what it prints

    def notes(self) -> dict:
        """What a state read must say beside its fields: dialogue_notes, a named screen no tool reads, a moving party."""
        out = {"note": SCREEN_NOTES[self.screen]} if self.screen in SCREEN_NOTES else self.dialogue_notes()
        why = party_note(self)
        return {**out, "party_note": why} if why else out

    def partner_slots(self, ledger=None) -> set[int]:
        return partner_slots(self.battle_format, self.party, ledger, self.party_order)

    def dialogue_notes(self) -> dict:
        """`options` or `note` for a dialogue read whose text and cursor alone would mislead: a list, a call without
        text, a held field with no box."""
        if self.mode != "dialogue" or self.screen == "start_menu":
            return {}
        if self.prompt_open:
            if self.options:
                return {"options": self.options}
            what = f"the PC's menu ({self.choices} options)" if self.pc_menu else f"a list of {self.choices} options"
            return {"note": f"{what} is open and their names cannot be read: `look` shows "
                            "them, then choose(n) with 0 for the top one"} if self.choices > 2 else {}
        if self.text:
            return {}
        if self.call_unread:
            return {"note": CALL_UNREAD}
        if self.screen == "match_call":
            return {"note": "a phone call is open: it rings or its page has no text yet"}
        return {"note": NO_BOX_NOTE}

    def flag(self, n: int) -> bool:
        i = n // 8
        return i < len(self.flags) and bool(self.flags[i] >> (n % 8) & 1)

    def var(self, n: int) -> int | None:
        """Variable n's value; None when unread (no symbol, out of the array read, a special var), never 0."""
        i = 2 * (n - VARS_START)
        return struct.unpack_from("<H", self.vars, i)[0] if 0 <= i <= len(self.vars) - 2 else None

    def trainer_beaten(self, tid: int) -> bool | None:
        """Trainer tid's flag; None when the flag base is unknown or the flag lies past the flags read."""
        if self.trainer_flags_start is None or (self.trainer_flags_start + tid) // 8 >= len(self.flags):
            return None
        return self.flag(self.trainer_flags_start + tid)

    def summary(self, ledger=None) -> dict:
        """`ledger` (the run's): tells the partner's Pokémon in a party read in the menu's order."""
        partner = self.partner_slots(ledger)
        out = {
            "frame": self.frame,
            "mode": self.mode,
            "map": [self.map_group, self.map_num],
            "pos": [self.x, self.y],
            "elevation": self.elevation,
            "facing": self.facing,
            "player": self.player_name,
            "player_gender": self.player_gender,
            "party": [{**_mon_summary(m), **({"partner": True} if i in partner else {})}
                      for i, m in enumerate(self.party)],
            "enemy": None
            if self.enemy_party is None
            else [_mon_summary(m) for m in self.enemy_party],
        }
        if self.screen:
            out["screen"] = self.screen
        if self.mode == "dialogue":
            out["text"] = self.text
            out["prompt_open"] = self.prompt_open
            if self.prompt_open:
                out["cursor"] = self.cursor
        out.update(self.notes())
        return start_menu_view(out)


def party_note(state) -> str | None:
    """What a party list of `state` must say beside its rows: incomplete, or in the open menu's order."""
    return PARTY_GAP if getattr(state, "party_gap", False) else \
        MENU_ORDER if getattr(state, "party_order", "team") == "menu" else None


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


def _decode_slots(raw: bytes, count: int, layout: str) -> list:
    """The filled slots, empty ones skipped; each Mon carries its true slot index as `slot` (a two-trainer double
    battle's second trainer starts at enemy slot 3, after an empty one)."""
    out: list = []
    for i in range(count):
        mon = decode_party_mon(raw[i * PARTY_MON_SIZE : (i + 1) * PARTY_MON_SIZE], layout)
        if mon is None:
            continue
        if not isinstance(mon, dict):
            mon.slot = i        # not a dataclass field: get_state's asdict and Mon equality stay as they were
        out.append(mon)
    return out


def _optional(p: Profile, name: str):
    sym = p.symbols.get(name)
    return sym if sym is not None and sym.evidence else None


def start_menu_view(out: dict) -> dict:
    """A state dict read with the start menu open shown as the menu it is (note 344): mode `menu`, `menu` "start", none
    of the text-box fields (its clock window reads as text, its list as a prompt)."""
    if out.get("screen") == "start_menu":
        for k in ("screen", "text", "prompt_open", "cursor", "box_sig", "call_waits", "options", "note"):
            out.pop(k, None)
        out.update(mode="menu", menu="start")
    return out


def menu_window_ok(win: bytes) -> bool:
    """`win` (a struct Window) is allocated and narrower than the field message box a stale sMenu can still name.
    20 tiles is not an engine rule: it is chosen between the widest menu measured (14) and the message box (26-27).
    Height is not checked: grids, scrolling lists and titled menus are not 2 tiles per entry."""
    if win[:3] == NAME_BOX and win[4] == 2:     # it can take the window id a stale sMenu still names
        return False
    # shortcut: a real prompt drawn in a window 20+ tiles wide reads as no prompt; read the menu's own state when a ROM shows one
    return win[0] != 0xFF and win[3] < 20


_team: list[tuple] = []   # (personality, species) in team order: the party as last read outside the in-battle party menu


def battle_flag_on(p: Profile, flag: int | None) -> bool:
    """gMain.inBattle's bit is set (`flag`; None: not discovered)."""
    sym = _optional(p, BATTLE_FLAG)
    return flag is not None and sym is not None and bool(flag & (sym.mask if sym.mask is not None else 0xFF))


def battle_menu_open(p: Profile, callback2: int, flag: int | None) -> bool:
    """The party menu is open in a battle: its callback2, with gMain.inBattle's bit (`flag`; None: not discovered)."""
    return battle_flag_on(p, flag) and p.mode_signatures.get("party_menu") == callback2


def bag_asks(c: EmuClient, p: Profile) -> bool:
    """With the bag open: a script opened it for the player to choose an item (BAG_CHOOSE)."""
    bp, pocket = _optional(p, "gBagPosition"), _optional(p, "gBagPosition.pocket")
    return bp is not None and pocket is not None and pocket.addr - bp.addr == BAG_POCKET \
        and c.read(bp.addr + BAG_LOCATION, 1)[0] == BAG_CHOOSE


def party_menu_kind(c: EmuClient, p: Profile) -> str | None:
    """With the party menu open: its PARTY_MENU_KINDS name; None for any other kind, or without gPartyMenuCursor."""
    sym = _optional(p, "gPartyMenuCursor")
    return PARTY_MENU_KINDS.get(c.read(sym.addr - 1, 1)[0] & 0xF) if sym is not None else None


def team_order(mons: list, menu_open: bool, battle: bool = False) -> list | None:
    """The party in team order (as outside a battle). While the party menu is open in a battle the game holds
    gPlayerParty in battle order (UpdatePartyToBattleOrder: the active one first; field order again when it closes):
    it is put back by personality against the last read outside that menu. None when that cannot be done (no such
    read, an unreadable slot, other Pokemon): the team order is unknown, the party is only in the menu's order.
    Only a fully readable party is cached. In a battle (`battle`) the cache is kept while the Pokemon are the same:
    the team order cannot change there, and a read while the menu is still initialising is already in battle order."""
    keys = [(getattr(m, "personality", None), getattr(m, "species", None)) for m in mons]
    if not menu_open:
        if all(k[0] is not None for k in keys) and not (
                battle and _team and sorted(k[0] for k in keys) == sorted(k[0] for k in _team)):
            _team[:] = keys
        return mons
    if any(k[0] is None for k in keys) or sorted(k[0] for k in keys) != sorted(k[0] for k in _team):
        return None
    left, out = list(range(len(mons))), []
    for pers, sp in _team:     # the species tells apart two that share a personality (Ninjask and Shedinja)
        i = next((i for i in left if keys[i] == (pers, sp)), None)
        i = next(i for i in left if keys[i][0] == pers) if i is None else i
        left.remove(i)
        out.append(mons[i])
    return out


def number_team(team: list, partner: bool) -> None:
    """Each Mon's team slot as its `slot`, after team_order put the open menu's rows (`slot` until now) back. Beside a
    partner theirs start at slot 3 even with fewer than three of ours."""
    ours = len(team) - sum(m.slot in MENU_PARTNER_ROWS for m in team) if partner else len(team)
    for i, m in enumerate(team):
        m.slot = i if i < ours else PARTNER_SLOTS[0] + i - ours


def _engine_badge_flags(p) -> list[int] | None:
    """1.15.2 on, without discovered badge_flags: the engine's FLAG_BADGE01_GET .. NUM_BADGES (with the ROM's patch;
    H&S 0x880, 16). None otherwise: the reader never guesses 1.9.3's flags. Cached per ROM, layout and engine."""
    flags = _engine_badge_flags_of(getattr(p, "rom_id", None), getattr(p, "layout", None),
                                   (getattr(p, "mechanics", None) or {}).get("engine"))
    return list(flags) if flags is not None else None


def badges_readable(p) -> bool:
    """Whether read_state counts badges (GameState.badges not None): sb1.flags found and the badge flags known."""
    return _optional(p, "sb1.flags") is not None and bool(p.mechanics.get("badge_flags") or _engine_badge_flags(p))


def read_badges(c: EmuClient, p: Profile) -> list | None:
    """The badge numbers owned, as read_state's GameState.badges (two reads); None when unread."""
    flags_sym, bf = _optional(p, "sb1.flags"), p.mechanics.get("badge_flags") or _engine_badge_flags(p)
    if not (flags_sym and bf) or max(bf) // 8 >= flags_sym.size:
        return None
    base = struct.unpack("<I", c.read(require(p, "gSaveBlock1Ptr").addr, 4))[0]
    if not EWRAM_START <= base <= EWRAM_END - 8:
        return None
    lo = min(bf) // 8
    raw = c.read(base + flags_sym.addr + lo, max(bf) // 8 - lo + 1)
    return [i + 1 for i, n in enumerate(bf) if raw[n // 8 - lo] >> (n % 8) & 1]


@functools.cache
def _engine_badge_flags_of(rom_id, layout, engine) -> tuple[int, ...] | None:
    from types import SimpleNamespace

    from pipeline.rom.extract.scan import badge_flags
    from pipeline.rom.tables import from_layout
    p = SimpleNamespace(rom_id=rom_id, layout=layout, mechanics={"engine": engine} if engine else {})
    return tuple(badge_flags(p)) if from_layout(p) else None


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
    objs_sym = _optional(p, "gObjectEvents")
    lock_sym = _optional(p, "sLockFieldControls")
    menu_sym = _optional(p, "sMenu")
    text_sym = _optional(p, "gStringVar4")
    win_sym = _optional(p, "gWindows")
    flags_sym = _optional(p, "sb1.flags")
    vars_sym = _optional(p, "sb1.vars")
    money_sym = _optional(p, "sb1.money")
    key_sym = _optional(p, "sb2.encryptionKey") if sb2_ptr else None
    tid_sym = _optional(p, "sb2.playerTrainerId") if sb2_ptr else None
    gender_sym = _optional(p, "sb2.playerGender") if sb2_ptr else None
    inbattle_sym = _optional(p, BATTLE_FLAG)
    dialogue_syms = bool(lock_sym and menu_sym and text_sym and win_sym)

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
    if objs_sym:
        ranges.append((objs_sym.addr, OBJ_BYTES))
    if dialogue_syms:
        ranges.append((lock_sym.addr, 1))
        ranges.append((menu_sym.addr, MENU_BYTES))
        ranges.append((win_sym.addr, WINDOW_BYTES * WINDOW_COUNT))   # window 0 is the field message box
    if inbattle_sym:
        ranges.append((inbattle_sym.addr, 1))                        # last: the indices above stay as they are
    res = c.read_many(ranges)
    sb1_base = struct.unpack("<I", res[0])[0]
    sb2_base = struct.unpack("<I", res[1])[0] if sb2_ptr else 0
    count = res[2][0]
    party_raw = res[3]
    callback2 = struct.unpack_from("<I", res[4], 4)[0]
    enemy_raw = res[5] if enemy else None
    idx = 6 if enemy else 5
    obj_raw = res[idx] if objs_sym else None
    if objs_sym:
        idx += 1
    lock = res[idx][0] if dialogue_syms else 0
    menu_raw = res[idx + 1] if dialogue_syms else b""
    wins = res[idx + 2] if dialogue_syms else b""
    box_win = wins[:WINDOW_BYTES]

    mode: Mode = "unknown"
    for name in ("overworld", "battle"):
        if p.mode_signatures.get(name) == callback2:
            mode = name  # type: ignore[assignment]
            break
    overworld_cb = p.mode_signatures.get("overworld") == callback2
    if mode != "battle" and dialogue_syms and lock == 1 and overworld_cb:
        mode = "dialogue"
    # The party menu's callback2 is the same in and out of a battle: gMain.inBattle (when discovered) tells them apart
    in_battle = bool(inbattle_sym) and bool(res[-1][0] & (inbattle_sym.mask if inbattle_sym.mask is not None else 0xFF))
    if mode == "unknown" and in_battle and p.mode_signatures.get("party_menu") == callback2:
        mode = "battle"
    if count > 6:
        count = 0
        mode = "unknown"
    # The count can lag the slots: a catch swapped into slot 2 of a full party sets it to 3 (GiveMonToPlayer) until the
    # game counts again. A Pokémon past it with the OT of one before it is the player's (a tag partner's never is).
    slots = _decode_slots(party_raw, 6, p.layout) if 0 < count < 6 else []
    ots = {getattr(m, "ot_id", None) for m in slots if getattr(m, "slot", 6) < count} - {None}
    if any(getattr(m, "slot", 0) >= count and m.ot_id in ots for m in slots):
        count = 6
    left_out = any(getattr(m, "slot", 0) >= count for m in slots)    # another OT's: a traded member, or a tag partner's
    # The mode stays unknown there: every caller already presses nothing on unknown and never takes its party as real.
    # The party menu is named; inside a battle its mode is battle only through gMain.inBattle (above): without that
    # symbol it stays unknown (gBattleTypeFlags outlives a battle; only expansion clears gBattleMons)
    screen = next((n for n in ("title", "main_menu", "pokenav", "party_menu", "mart_list") if p.mode_signatures.get(n) == callback2), None)
    if mode == "unknown" and screen == "party_menu":
        screen = party_menu_kind(c, p) or screen
    if mode == "unknown" and callback2 in (p.mode_signatures.get("bag"), p.mode_signatures.get("field_bag")) and bag_asks(c, p):
        screen = "bag_choose"
    if mode == "unknown" and screen is None and POKENAV_CALL_WINDOW in (
            wins[i: i + 8] for i in range(0, len(wins), WINDOW_BYTES)):
        screen = "pokenav"      # a profile without its signature still knows it by the call window

    if not EWRAM_START <= sb1_base <= EWRAM_END - 8:
        # Garbage SaveBlock1 pointer (title screen / mid-load): nothing pointer-relative is valid.
        return GameState(frame=0, mode="unknown", map_group=0, map_num=0, x=0, y=0, party=[], screen=screen)

    # Round trip 2: pointer-relative reads (plus the frame counter, in the same trip).
    ranges2 = [(sb1_base + pos.addr, 4), (sb1_base + loc.addr, 2)]
    if name_sym:
        ranges2.append((sb2_base + name_sym.addr, 8))
    flags_idx = money_idx = key_idx = -1
    if flags_sym:
        flags_idx = len(ranges2)
        ranges2.append((sb1_base + flags_sym.addr, flags_sym.size))
    vars_idx = -1
    if vars_sym:
        vars_idx = len(ranges2)
        ranges2.append((sb1_base + vars_sym.addr, vars_sym.size))
    if money_sym and key_sym:
        money_idx = len(ranges2)
        ranges2.append((sb1_base + money_sym.addr, 4))
        key_idx = len(ranges2)
        ranges2.append((sb2_base + key_sym.addr, 4))
    tid_idx = -1
    if tid_sym:
        tid_idx = len(ranges2)
        ranges2.append((sb2_base + tid_sym.addr, 4))
    gender_idx = -1
    if gender_sym:
        gender_idx = len(ranges2)
        ranges2.append((sb2_base + gender_sym.addr, 1))
    exp_sym, exp_idx = _optional(p, EXP_SETTING), -1
    if exp_sym:
        exp_idx = len(ranges2)
        ranges2.append((exp_sym.addr, 1))
    cap_sym, cap_idx = _optional(p, CAP_SETTING), -1
    if cap_sym:
        cap_idx = len(ranges2)
        ranges2.append((cap_sym.addr, 1))
    abil_sym, abil_idx = _optional(p, ABILITY_SETTING), -1
    if abil_sym:
        abil_idx = len(ranges2)
        ranges2.append((abil_sym.addr, 1))
    btype_sym = _optional(p, "gBattleTypeFlags") if mode == "battle" else None
    btype_idx = -1
    if btype_sym:
        btype_idx = len(ranges2)
        ranges2.append((btype_sym.addr, 4))
    cursor, window_id, win_idx = 0, 0, -1
    if mode == "dialogue" or (dialogue_syms and lock == 1):
        cursor, window_id = menu_raw[2], menu_raw[5]
        if window_id < WINDOW_COUNT:
            win_idx = len(ranges2)
            ranges2.append((win_sym.addr + window_id * WINDOW_BYTES, WINDOW_BYTES))
    # gStringVar4 keeps the last message long after its box closed (a trainer walking up showed the nurse's
    # goodbye). The field message prints it on window 0, and closing the box (HideFieldMessageBox ->
    # ClearDialogWindowAndFrame) fills that window's pixels with colour 1; a freshly loaded map has them zeroed.
    # So the text is current only while window 0 holds a glyph pixel (colour >= 2).
    text_idx = box_idx = -1
    if mode == "dialogue" and box_win[0] != 0xFF:
        box_ptr = struct.unpack_from("<I", box_win, 8)[0]
        box_n = min(box_win[3] * box_win[4] * 32, BOX_BYTES, EWRAM_END - box_ptr)
        if EWRAM_START <= box_ptr < EWRAM_END and box_n > 0:
            box_idx = len(ranges2)
            ranges2.append((box_ptr, box_n))
    # A Match Call prints on its own window (window 0 stays clear) and starts with a ROM "……" page while gStringVar4
    # still holds the last field message: its text is current only while that window's printer reads gStringVar4.
    # gTextPrinters[windowId] (gflib text.c AddTextPrinter), counted from the verified printer of window 0 (B_WIN_MSG).
    printers = text_wait_printer(p) if mode == "dialogue" else None
    # 1.15.2 keeps its printers in a linked list and frees one when its message has printed
    head, tp = _optional(p, "sFirstTextPrinter"), p.layouts.get("TextPrinter")
    listed = head if mode == "dialogue" and tp and tp["next"] > LISTED_STATE else None
    call_id = None if mode != "dialogue" else next(
        (i for i in range(1, len(wins) // WINDOW_BYTES) if wins[i * WINDOW_BYTES: i * WINDOW_BYTES + 8] ==
         MATCH_CALL_WINDOW), None)
    call_idx = printer_idx = -1
    call_unread = call_id is not None and printers is None and listed is None
    if call_id is not None and not call_unread:
        w = wins[call_id * WINDOW_BYTES: (call_id + 1) * WINDOW_BYTES]
        call_ptr = struct.unpack_from("<I", w, 8)[0]
        if EWRAM_START <= call_ptr < EWRAM_END:
            call_idx = len(ranges2)
            ranges2.append((call_ptr, min(w[3] * w[4] * 32, BOX_BYTES, EWRAM_END - call_ptr)))
            printer_idx = len(ranges2)
            ranges2.append((listed.addr, 4) if printers is None else (printers + call_id * PRINTER_SIZE, PRINTER_SIZE))
    tasks_sym, tasks_idx = _optional(p, "gTasks") if listed else None, -1
    if tasks_sym:
        tasks_idx = len(ranges2)
        ranges2.append((tasks_sym.addr, tasks_sym.size))
    if box_idx >= 0 or call_idx >= 0:
        text_idx = len(ranges2)
        ranges2.append((text_sym.addr, TEXT_BYTES))
    results = c.batch([("ping", {}), ("read_ranges", {"ranges": [[a, n] for a, n in ranges2]})])
    frame = int(results[0]["frame"])
    res2 = [bytes.fromhex(h) for h in results[1]]
    x, y = struct.unpack("<HH", res2[0])
    map_group, map_num = res2[1][0], res2[1][1]
    player = decode_text(res2[2]) if name_sym else ""

    prompt_open = win_idx >= 0 and menu_window_ok(res2[win_idx])
    choices = menu_raw[4] - menu_raw[3] + 1 if prompt_open else 0
    options, listing = None, _open_list(c, res2[tasks_idx], wins) if tasks_idx >= 0 else None
    if listing:         # sMenu is left from an earlier menu then
        prompt_open, (cursor, choices, options) = True, listing
    shown = box_idx >= 0 and any(b & 0xEE for b in res2[box_idx])   # some 4bpp pixel >= 2
    text = decode_text(res2[text_idx]) if shown else ""
    own_pc = None
    if player and text.casefold().replace("’", "'") == f"{player}'s PC".casefold():
        own_pc, text = text, ""     # the PC list builds its own entry in gStringVar4 (CreatePCMultichoice): not the question on screen
    box_sig = hash(res2[box_idx]) if box_idx >= 0 else None
    call_waits = False
    if call_idx >= 0 and not shown:
        pix, prn = res2[call_idx], res2[printer_idx]
        drawn = any(b & 0xF not in (0, MATCH_CALL_FILL) or b >> 4 not in (0, MATCH_CALL_FILL) for b in pix)
        waits = printers is not None and printer_state(prn) == "paging"
        printed = printers is not None and not prn[PRINTER_ACTIVE]
        if printers is None:
            prn = _listed_printer(c, struct.unpack("<I", prn)[0], tp["next"], call_id)
            waits, printed = prn is not None and prn[LISTED_STATE] in LISTED_WAITS, prn is None
        reads_msg = prn is None or \
            text_sym.addr <= struct.unpack_from("<I", prn, 0)[0] < text_sym.addr + TEXT_BYTES
        screen, box_sig = "match_call", hash(pix)
        text = decode_text(res2[text_idx]) if drawn and reads_msg else ""
        # A at a \p page (the "……" one too), or once the message has printed (PrintMessage then waits for A or B)
        call_waits = drawn and (waits or (reads_msg and printed))

    fmt = battle_format(struct.unpack("<I", res2[btype_idx])[0]) if btype_idx >= 0 else \
        "partner" if screen == "battle_lineup" else None       # the partner's three are in the party already
    # beside a partner empty slots are normal (fewer than three of ours) and the count stops at the first one
    raw_mons = _decode_slots(party_raw, 6 if fmt == "partner" and count else count, p.layout)
    # before team_order below: it renumbers these same Mons
    party_gap = any(getattr(m, "slot", i) != i and (i == 0 or m.ot_id in {getattr(x, "ot_id", None) for x in raw_mons[:i]})
                    for i, m in enumerate(raw_mons))
    mons = team_order(raw_mons, battle_menu_open(p, callback2, res[-1][0] if inbattle_sym else None), in_battle)
    party_order = "team" if mons is not None else "menu"
    mons = raw_mons if mons is None else mons
    if mons is not raw_mons:
        number_team(mons, fmt == "partner")      # all are Mons: team_order matched each by personality
    enemy_mons = None
    if mode == "battle" and enemy_raw is not None:
        enemy_mons = _decode_slots(enemy_raw, 6, p.layout)

    flags = res2[flags_idx] if flags_idx >= 0 else b""
    pc_menu = own_pc is not None and prompt_open and not listing
    if pc_menu:
        text, options = _pc_menu(p, own_pc, choices, flags)
    elif prompt_open and not listing and mode == "dialogue":
        options = _script_list(c, p, choices)
    badges = None
    badge_flags = p.mechanics.get("badge_flags") or _engine_badge_flags(p)
    if flags and badge_flags and max(badge_flags) // 8 < len(flags):   # a flag past the read: unknown, not unowned
        badges = [i + 1 for i, n in enumerate(badge_flags) if flags[n // 8] >> (n % 8) & 1]
    money = None
    if money_idx >= 0:
        money = struct.unpack("<I", res2[money_idx])[0] ^ struct.unpack("<I", res2[key_idx])[0]

    objects, elevation, facing = decode_objects(obj_raw) if obj_raw else ([], 0, None)

    st = GameState(
        elevation=elevation, last_elevation=player_last_elevation(obj_raw) if obj_raw else None, facing=facing,
        objects=objects,
        frame=frame, mode=mode, map_group=map_group, map_num=map_num, x=x, y=y,
        party=mons, party_order=party_order, enemy_party=enemy_mons, player_name=player,
        text=text, prompt_open=prompt_open, cursor=cursor,
        badges=badges, money=money, flags=flags,
        player_id=struct.unpack("<I", res2[tid_idx])[0] if tid_idx >= 0 else None,
        player_gender={0: "male", 1: "female"}.get(res2[gender_idx][0]) if gender_idx >= 0 else None,
        box_sig=box_sig, screen=screen, call_waits=call_waits,
        battle_format=fmt,
    )
    st.vars = res2[vars_idx] if vars_idx >= 0 else b""
    st.pc_menu = pc_menu
    st.choices, st.options, st.list_menu, st.call_unread = choices, options, listing is not None, call_unread
    # a tag partner's start at slot 3, after at most three of ours: past a higher count, or in a battle without a partner,
    # it is a traded member. shortcut: with 3 or fewer outside such a battle the two look alike and nothing is said
    st.party_gap = fmt != "partner" and (party_gap or left_out and (count > 3 or fmt in ("single", "double")))
    if exp_idx >= 0:
        factors = (p.mechanics.get("exp_cap") or {}).get("setting_factors") or []
        n = res2[exp_idx][0] & (exp_sym.mask if exp_sym.mask is not None else 0xFF)
        st.exp_setting = factors[n] if n < len(factors) else None
    if cap_idx >= 0:
        st.game_level_cap = _game_level_cap((p.mechanics.get("exp_cap") or {}).get("game_cap") or {},
                                            res2[cap_idx][0], cap_sym.mask or 0xFF, badges, flags)
    if abil_idx >= 0:
        st.ability_overrides = set_abilities(p, res2[abil_idx][0], mons)
    st.trainer_flags_start = p.mechanics.get("flag_bases", {}).get("trainer_flags_start")
    return st


def set_abilities(p: Profile, raw: int, mons: list) -> dict[int, str]:
    """{species: the ability in its slot 0} while the ABILITY_SETTING byte `raw` is on ({} when off), written on `mons`."""
    if not raw & p.symbols[ABILITY_SETTING].mask:
        return {}
    by = {int(k): v for k, v in p.mechanics["ability_setting"]["by_species"].items()}
    for m in mons:
        if getattr(m, "ability_slot", None) == 0:
            m.ability_name = by.get(m.species)
    return by


def _game_level_cap(game: dict, raw: int, mask: int, badges: list | None, flags: bytes) -> int | None:
    """The level at which the game itself stops exp now (mechanics exp_cap.game_cap): 100 while its setting is off, the level
    of the first set flag in ``flags``, else the setting's row by badge count (its last entry from there on). None: unread."""
    by_setting, n = game.get("by_setting") or [], (raw & mask) // (mask & -mask)
    if n >= len(by_setting):
        return None
    if by_setting[n] is None:
        return 100
    for flag, level in game.get("flags") or []:
        if flag // 8 >= len(flags):
            return None
        if flags[flag // 8] >> (flag % 8) & 1:
            return level
    return by_setting[n][min(len(badges), len(by_setting[n]) - 1)] if badges is not None else None


def _pc_menu(p: Profile, own: str, choices: int, flags: bytes) -> tuple[str, list | None]:
    """(question, names or None) of the open PC menu, from what the ROM's code draws (layouts.PCStorage.pc_menu, per
    ROM): the storage PC under the name its flag picks, ``own`` (the player's), then the rest for this many entries."""
    pc = (p.layouts.get("PCStorage") or {}).get("pc_menu") or {}
    storage, rest = pc.get("storage"), (pc.get("rest") or {}).get(str(choices))
    names = None
    if storage and rest and storage["flag"] // 8 < len(flags):      # a flag past the read: unknown, not clear
        known = flags[storage["flag"] // 8] >> (storage["flag"] % 8) & 1
        names = [storage["set" if known else "clear"], own, *rest]
    return pc.get("question", ""), names


def _script_list(c: EmuClient, p: Profile, choices: int) -> list | None:
    """The names of the list the running script waits on, else None: a `multichoice` command's ROM list, or one that a
    `callnative` before a `waitstate` drew from item ids in variables (layouts.ScriptLists.natives). gStringVar4 and
    sMenu do not hold them; the script's last command says which list it is. The count must be the open menu's."""
    ctx, lay = _optional(p, "sGlobalScriptContext"), p.layouts.get("ScriptLists") or {}
    if ctx is None or not lay:
        return None
    raw = c.read(ctx.addr, 12)
    at = struct.unpack_from("<I", raw, 8)[0]
    if raw[1] != SCRIPT_RUNNING or not ROM_BASE + 6 <= at < ROM_BASE + 0x02000000:
        return None
    cmd = c.read(at - 6, 6)
    word = lambda a: struct.unpack("<I", c.read(a, 4))[0]       # noqa: E731
    if cmd[1] == 0x6F or cmd[0] in (0x70, 0x71):                # multichoice; multichoicedefault, multichoicegrid
        n = cmd[4] if cmd[1] == 0x6F else cmd[3]
        if n >= lay["count"]:
            return None
        entries, count = struct.unpack("<IB", c.read(lay["multichoice"] + 8 * n, 5))
        if count != choices or not ROM_BASE < entries < ROM_BASE + 0x02000000:
            return None
        ptrs = [struct.unpack_from("<I", c.read(entries, 8 * count), 8 * i)[0] for i in range(count)]
    elif cmd[0] == 0x23 and cmd[5] == 0x27 and (
            nat := (lay.get("natives") or {}).get(f"0x{struct.unpack_from('<I', cmd, 1)[0]:08X}")):
        from pipeline.rom.layout import load_layout
        items = p.rom_tables["items"]
        name = int(str(items["addr"]), 0) + load_layout(p).structs["item"]["name_ptr"]
        if not 1 < choices <= len(nat["item_vars"]) + 1:
            return None
        ids = [int.from_bytes(c.read(a, 2), "little") for a in nat["item_vars"][:choices - 1]]
        if not all(0 < i < items["count"] for i in ids):
            return None
        ptrs = [*(word(name + items["stride"] * i) for i in ids), nat["last_text"]]
    else:
        return None
    if not all(ROM_BASE < a <= ROM_BASE + 0x02000000 - LIST_NAME_BYTES for a in ptrs):
        return None
    names = [decode_text(t).strip() for t in c.read_many([(a, LIST_NAME_BYTES) for a in ptrs])]
    return names if all(names) else None


def _open_list(c: EmuClient, tasks: bytes, wins: bytes) -> tuple[int, int, list | None] | None:
    """(cursor, entries, names or None) of the ListMenu a task holds (list_menu.c: a script's dynamic multichoice), else
    None. Its task function is unknown, so every field must read as one: code and data pointers, counts, the window."""
    for i in range(0, len(tasks) - TASK_SIZE + 1, TASK_SIZE):
        d = tasks[i + TASK_DATA: i + TASK_SIZE]
        items, move, show, counts = struct.unpack_from("<4I", d, 0)
        total, rows, win = counts & 0xFFF, counts >> 12 & 0xFFF, d[16]
        scroll, row = struct.unpack_from("<2H", d, 24)
        code = lambda a: a & 1 and ROM_BASE < a < ROM_BASE + 0x02000000  # noqa: E731
        data = lambda a, n: EWRAM_START <= a <= EWRAM_END - n or ROM_BASE < a <= ROM_BASE + 0x02000000 - n  # noqa: E731
        if tasks[i + TASK_ACTIVE] != 1 or items % 4 or not data(items, 8) or not code(move) or not (show == 0 or code(show)) \
                or not (0 < rows <= total and row < rows and scroll + rows <= total) \
                or win >= WINDOW_COUNT or wins[win * WINDOW_BYTES] == 0xFF:
            continue
        names = None
        if total <= LIST_NAMES and not d[23] & 0x80 and data(items, 8 * total):     # 0x80 isDynamic: names not in memory
            ptrs = [a for a, _id in struct.iter_unpack("<Ii", c.read(items, 8 * total))]
            if all(data(a, LIST_NAME_BYTES) for a in ptrs):
                names = [decode_text(t).strip() for t in c.read_many([(a, LIST_NAME_BYTES) for a in ptrs])]
        return scroll + row, total, names if names and all(names) else None
    return None


def _listed_printer(c: EmuClient, at: int, next_off: int, window: int) -> bytes | None:
    """The live text printer of `window` in the linked list that starts at `at`; None when none is alive."""
    for _ in range(WINDOW_COUNT):
        if at % 4 or not EWRAM_START <= at <= EWRAM_END - next_off - 4:
            return None
        raw = c.read(at, next_off + 4)
        if raw[LISTED_WINDOW] == window and raw[LISTED_FLAGS] & LISTED_ACTIVE:
            return raw
        at = struct.unpack_from("<I", raw, next_off)[0]
    return None


def check_rom(c: EmuClient, p: Profile) -> None:
    fp = p.fingerprint
    if not fp or "offset" not in fp or "hex" not in fp:
        raise ProfileError(f"profile {p.rom_id} has no fingerprint")
    want = bytes.fromhex(fp["hex"])
    got = c.read_many([(ROM_BASE + int(fp["offset"]), len(want))])[0]
    if got != want:
        raise ProfileError(f"loaded ROM does not match profile {p.rom_id}")
