"""``field_menus`` discovery: the field menus (start menu, party menu, party submenu, field bag) and
``gPlayerAvatar``. Self-driving: no questions, the player stands in the overworld.

Presses only START, Up/Down/Left/Right, B, and A on exactly two entries whose *decoded text* matches
(POKéMON in the start menu, BAG in the start menu) plus A on party slot 1 (cursor verified at 0) to
open its submenu. Never A on anything else (no SAVE, no OPTION, no item, no party action).

Menu text: the menus draw ROM strings, so the entries are read, not guessed. Each of the start menu
and the party submenu keeps an array of u8 action ids in EWRAM, each indexing a ROM table of
``{u8 *text, func}`` (8-byte entries). The array is found by structure: ``sMenu`` gives the entry
count; a run of that many distinct bytes whose table entries decode to the text we need, with a
ROM table located through the pointer to a required text. Entry i's text is then
``table[list[i]].text``. Where two menus share the screen's ``callback2`` (start menu = overworld,
party submenu = party menu, field bag = battle bag) ``mode_signatures`` records the callback2 and
``layouts.FieldMenus`` records what tells the screens apart. Cursor bytes follow the usual rule
(D-068): press, one byte +1, restore. Struct offsets are taken from the profile and from values
seen, not from a header.
"""

from __future__ import annotations

import struct

from pipeline.battle.screen import stable_overworld
from pipeline.battle.switch import CANCEL_SLOT
from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.charmap import decode_text, encode_text
from pipeline.rom.discover.battle import UI_WAIT, _byte, _cands, _cycle, _tap
from pipeline.rom.discover.core import (
    EWRAM, IDLE_FRAMES, ROM_RANGE, Found, Snapshot, clear_winner, literal_offsets, snapshot, uses_text,
)
from pipeline.rom.discover.map import OBJ_SIZE, OBJ_SLOTS
from pipeline.rom.discover.naming_screen import heap_headers
from pipeline.rom.symbols import pret_addrs, pret_tiebreak
from pipeline.world.rom_image import ROM_BASE, RomImage

PRODUCES = ("mode:start_menu", "mode:party_menu", "mode:party_submenu", "mode:field_bag",
            "symbol:gStartMenuCursor", "symbol:gPartyMenuCursor", "symbol:gPartySubmenuCursor",
            "symbol:sStartMenuActions", "symbol:sPartySubmenuActions", "symbol:sPartyMenuInternal",
            "symbol:gPlayerAvatar", "layout:PlayerAvatar", "layout:FieldMenus", "layout:PartyMenuInternal")
NEEDS = ("gMain", "sMenu", "gObjectEvents", "gPlayerPartyCount", "sLockFieldControls")
ENTRY_SIZE = 8                  # {const u8 *text; func}
MAX_INDEX = 48                  # largest action id considered when locating a table
MAX_TEXT = 40
RAMP_SHARE = 0.5
SMENU_CURSOR, SMENU_MIN, SMENU_MAX, SMENU_WINDOW = 2, 3, 4, 5
WINDOW_BYTES, WINDOW_COUNT = 12, 32
ENTER_POLLS = 12
BACK_PRESSES = 5
TURN_SAMPLES = 14
FACING_KEY = {1: "Down", 2: "Up", 3: "Left", 4: "Right"}
PLAYER_FLAG = 1 << 16
FLAG_ON_FOOT, FLAG_CONTROLLABLE = 0x01, 0x20
FLAGS_NOT_WALKING = 0x1E        # mach/acro bike, surfing, underwater: all clear while walking
SURF_BIT_PRIOR = 0x08           # PLAYER_AVATAR_FLAG_SURFING (expansion; pret pokeemerald global.fieldmap.h:291 too): a prior until seen surfing
AVATAR_SIZE = 8


# -- ROM tables: {text, func} entries ---------------------------------------------------
def _rom_bytes(rom: RomImage) -> bytes:
    return rom.bytes_at(ROM_BASE, len(rom))


def _is_rom(v: int) -> bool:
    return ROM_RANGE[0] <= v < ROM_RANGE[1]


def string_addrs(data: bytes, text: str) -> list[int]:
    """ROM addresses of the whole string ``text`` (terminated, not the tail of a longer one)."""
    pat = encode_text(text)                       # includes the 0xFF terminator
    out, i = [], data.find(pat)
    while i != -1:
        if i == 0 or data[i - 1] in (0xFF, 0x00):
            out.append(ROM_BASE + i)
        i = data.find(pat, i + 1)
    return out


def table_bases(data: bytes, text: str) -> list[int]:
    """Candidate bases of a ``{text, func}`` table: for every u32 slot holding the address of
    ``text`` (4-aligned, followed by a Thumb ROM pointer), every base that would put the slot at
    an entry index 0..MAX_INDEX-1."""
    bases: set[int] = set()
    for sa in string_addrs(data, text):
        pat = struct.pack("<I", sa)
        i = data.find(pat)
        while i != -1:
            if i % 4 == 0 and i + 8 <= len(data):
                func = struct.unpack_from("<I", data, i + 4)[0]
                if _is_rom(func) and func & 1:
                    for idx in range(MAX_INDEX):
                        if i - idx * ENTRY_SIZE >= 0:
                            bases.add(ROM_BASE + i - idx * ENTRY_SIZE)
            i = data.find(pat, i + 1)
    return sorted(bases)


def entry_text(data: bytes, base: int, idx: int) -> str | None:
    """Decoded text of ``table[idx]`` at ``base``, or None if the entry is not ``{ROM text, Thumb func}``."""
    o = base - ROM_BASE + idx * ENTRY_SIZE
    if o < 0 or o + ENTRY_SIZE > len(data):
        return None
    tp, fp = struct.unpack_from("<II", data, o)
    if not (_is_rom(tp) and _is_rom(fp) and fp & 1):
        return None
    t = tp - ROM_BASE
    end = data.find(b"\xff", t, t + MAX_TEXT)
    if end == -1:
        return None
    return decode_text(data[t:end + 1])


def _iota_extends(d: bytes, i: int, n: int) -> bool:
    """True if the n bytes at i sit inside a longer ascending-by-one counter table (an OAM/index
    array, not a menu list)."""
    run = d[i:i + n]
    if any(run[k + 1] != run[k] + 1 for k in range(n - 1)):
        return False
    before = d[i - 1] + 1 == run[0] if i > 0 else False
    after = i + n < len(d) and d[i + n] == run[-1] + 1
    return before or after


def _ramp(d: bytes, i: int, n: int) -> bool:
    """True if the 3n bytes around i are mostly a rising ramp (steps of +1, or repeats of a nonzero
    value): a lookup table of sorted values, not an action list."""
    win = d[max(0, i - n):i + 2 * n]
    steps = [(b - a) for a, b in zip(win, win[1:])]
    ramp = sum(1 for k, st in enumerate(steps) if st == 1 or (st == 0 and win[k] != 0))
    return len(steps) > 0 and ramp / len(steps) > RAMP_SHARE


def _literal_refs(data: bytes, value: int) -> bool:
    """True if some 4-aligned u32 in the ROM equals ``value`` (a code literal-pool reference)."""
    return next(literal_offsets(data, value), None) is not None


def referenced_table_bases(data: bytes, text: str) -> list[int]:
    """table_bases of ``text`` that the code refers to by a literal (ROM-only: the same for a whole session)."""
    return [b for b in table_bases(data, text) if _literal_refs(data, b)]


def find_action_lists(ewram: bytes, data: bytes, n: int, required: tuple[str, ...], *,
                      last: str | None = None, static: bool = False, count_after: bool = False,
                      bases: list[int] | None = None) -> list[tuple[int, int, list[str]]]:
    """``(address, table base, texts)`` for EWRAM runs of ``n`` distinct action ids that index a
    ROM ``{text, func}`` table (a table the code refers to by a literal) and decode to texts that
    contain every ``required`` one, end with ``last`` if given, and are not part of an ascending
    counter table. With ``static`` the list's own address must be a code literal too (a
    standalone array, not a struct member): this pins the first entry of the list. ``bases``: the
    referenced_table_bases of ``required[0]``, when the caller cached them."""
    if bases is None:
        bases = referenced_table_bases(data, required[0])
    out: list[tuple[int, int, list[str]]] = []
    if n < 2 or not bases:
        return out
    for i in range(len(ewram) - n):
        run = ewram[i:i + n]
        if max(run) >= MAX_INDEX or len(set(run)) != n or _iota_extends(ewram, i, n) or _ramp(ewram, i, n):
            continue
        for base in bases:
            texts = [entry_text(data, base, k) for k in run]
            if None in texts or not all(r in texts for r in required) or (last is not None and texts[-1] != last):
                continue
            if static and not _literal_refs(data, EWRAM[0] + i):
                continue
            if count_after and ewram[i + n] != n:     # a buffer followed by its own entry count
                continue
            out.append((EWRAM[0] + i, base, texts))
    return out


# -- sMenu / windows -----------------------------------------------------------------
def read_smenu(c: EmuClient, addr: int) -> dict:
    raw = c.read(addr, 12)
    return {"cursor": raw[SMENU_CURSOR], "min": raw[SMENU_MIN], "max": raw[SMENU_MAX],
            "window": raw[SMENU_WINDOW]}


def window_open(c: EmuClient, out: Found, wid: int) -> bool | None:
    g = out.symbols.get("gWindows")
    if g is None or wid >= WINDOW_COUNT:
        return None
    return c.read(g.addr + wid * WINDOW_BYTES, 1)[0] != 0xFF


# -- gPlayerAvatar ---------------------------------------------------------------------
def find_player_avatar(idle: Snapshot, frames: list[Snapshot], final: Snapshot) -> list[int]:
    """Addresses A where byte A is a walking flags byte (on foot + controllable, no bike/surf/
    underwater bit), constant over the turn, and byte A+2 is 0 before and after the turn and 1 in
    at least one frame during it (runningState TURN_DIRECTION)."""
    out: list[int] = []
    for base, d0 in idle.items():
        df = final[base]
        mids = [f[base] for f in frames]
        for i in range(len(d0) - 3):
            f0 = d0[i]
            if f0 & (FLAG_ON_FOOT | FLAG_CONTROLLABLE) != (FLAG_ON_FOOT | FLAG_CONTROLLABLE) or f0 & FLAGS_NOT_WALKING:
                continue
            if df[i] != f0 or d0[i + 2] != 0 or df[i + 2] != 0:
                continue
            if any(m[i] != f0 for m in mids) or not any(m[i + 2] == 1 for m in mids):
                continue
            out.append(base + i)
    return out


def _player_object(c: EmuClient, objs: int) -> tuple[int, int, int] | None:
    """``(slot, facing code, address)`` of the active player ObjectEvent."""
    raw = c.read(objs, OBJ_SLOTS * OBJ_SIZE)
    for s in range(OBJ_SLOTS):
        o = raw[s * OBJ_SIZE:(s + 1) * OBJ_SIZE]
        flags = struct.unpack_from("<I", o, 0)[0]
        if flags & 1 and flags & PLAYER_FLAG:
            return s, struct.unpack_from("<H", o, 0x18)[0] & 0x0F, objs + s * OBJ_SIZE
    return None


def step_avatar(c: EmuClient, out: Found, data: bytes) -> bool:
    objs = out.symbols["gObjectEvents"]
    me = _player_object(c, objs.addr)
    if me is None or me[1] not in FACING_KEY:
        out.pending["gPlayerAvatar"] = "no active player object with a facing direction; pressed nothing"
        return False
    slot, face, _ = me
    moving = c.read(me[2] + 0x18, 1)[0] >> 4        # movementDirection: a key equal to it walks/bumps, never turns
    key = next(k for code, k in sorted(FACING_KEY.items()) if code not in (face, moving))
    start_pos = c.read(me[2] + 0x10, 4)
    c.advance(IDLE_FRAMES)
    idle = snapshot(c)
    c.press([KeyPress(keys=(key,), hold=3, release=0)])    # a tap turns in place; a held key would step
    frames = []
    for _ in range(TURN_SAMPLES):
        c.advance(1)
        frames.append(snapshot(c))
    c.advance(30)
    final = snapshot(c)
    after = _player_object(c, objs.addr)
    turned = after is not None and after[1] != face and c.read(me[2] + 0x10, 4) == start_pos
    if after is not None and after[1] != face:         # turn back so the player ends as found
        c.press([KeyPress(keys=(FACING_KEY[face],), hold=3, release=0)])
        c.advance(30)
    if not turned:
        out.pending["gPlayerAvatar"] = (f"the player did not turn in place on {key} (facing {face} -> "
                                        f"{after[1] if after else None}) or moved; no avatar evidence")
        return False
    cands = find_player_avatar(idle, frames, final)
    end = objs.addr + OBJ_SLOTS * OBJ_SIZE
    near = [a for a in cands if end <= a < end + 0x100]
    uses = {a: sum(1 for _ in literal_offsets(data, a)) for a in cands} if len(cands) > 1 else {}
    pick = cands[0] if len(cands) == 1 else clear_winner(uses)
    why = f", taken the one with most ROM literals: {uses_text(uses)}" if uses else ""
    if pick is None and len(near) == 1:
        pick, why = near[0], f", taken the one right after gObjectEvents (0x{end:08X}), vanilla order prior"
    if pick is None:
        out.pending["gPlayerAvatar"] = ("flags byte (on foot + controllable) with runningState +2 going 0 -> 1 -> 0 "
                                        f"across a turn; {_cands(cands)}"
                                        + ("; the player must be free to turn in place (no wall bump: a press that "
                                           "reads as a step sets runningState 2, not 1); retry in open ground"
                                           if not cands else ""))
        return False
    flags = c.read(pick, 1)[0]
    out.pending.pop("gPlayerAvatar", None)
    out.add("gPlayerAvatar", pick, AVATAR_SIZE,
            f"turn in place (pressed {key}, facing {face} -> {after[1]}, position unchanged): "
            f"byte +0 reads 0x{flags:02X} (on foot + controllable, no bike/surf/underwater bit) throughout, byte +2 "
            f"(runningState) 0 -> 1 -> 0; {len(cands)} candidate(s)"
            + why
            + f". Player object is slot {slot} and its sprite is 0, so spriteId/objectEventId read 0 and do not discriminate")
    out.layouts["PlayerAvatar"] = {"flags_off": 0, "running_state_off": 2, "surf_bit": SURF_BIT_PRIOR,
                                   "surf_bit_confirmed": False}
    out.layouts["PlayerAvatar.evidence"] = {
        "flags_off": f"walking flags byte 0x{flags:02X}", "running_state_off": "0 -> 1 -> 0 over a turn in place",
        "surf_bit": f"PLAYER_AVATAR_FLAG_SURFING prior 0x{SURF_BIT_PRIOR:02X}: read clear (flags 0x{flags:02X}) while walking; "
                    "unconfirmed until the player is seen surfing"}
    return True


# -- menus ------------------------------------------------------------------------------
def _u32(c: EmuClient, addr: int) -> int:
    return struct.unpack("<I", c.read(addr, 4))[0]


def _wait_leave(c: EmuClient, cb2: int, sig: int) -> int | None:
    """callback2 once it differs from ``sig`` (and has held for a short wait), polling a few times."""
    for _ in range(ENTER_POLLS):
        v = _u32(c, cb2)
        if v != sig:
            c.advance(UI_WAIT)
            return _u32(c, cb2)
        c.advance(UI_WAIT)
    return None


def _lock(c: EmuClient, out: Found) -> int:
    return _byte(c, out.symbols["sLockFieldControls"].addr)


def _overworld_idle(c: EmuClient, out: Found) -> bool:
    return (stable_overworld(c, out.symbols["gMain"].addr + 4, out.mode_signatures["overworld"])
            and _lock(c, out) == 0)


def back_to_overworld(c: EmuClient, out: Found) -> bool:
    """B until the overworld is stable and unlocked (never anything but B)."""
    for i in range(BACK_PRESSES + 1):
        c.advance(30)
        if _overworld_idle(c, out):
            return True
        if i < BACK_PRESSES:
            _tap(c, "B", 60)
    return False


def _entries(c: EmuClient, out: Found, rom: bytes, required: tuple[str, ...], n: int,
             sym: str, what: str, resolve=None, fallback: dict | None = None, **kw) -> tuple[list[str], int] | None:
    """``fallback``: find_action_lists options tried when ``kw`` find no list."""
    ew = snapshot(c, (EWRAM,))[EWRAM[0]]
    cands = find_action_lists(ew, rom, n, required, **kw)
    if not cands and fallback:
        cands = find_action_lists(ew, rom, n, required, **fallback)
    pret = pret_tiebreak(out.sha1, sym, [a for a, _, _ in cands])
    if pret is not None:
        cands = [x for x in cands if x[0] == pret[0]]
    elif len(cands) > 1 and resolve is not None:
        pick = resolve([a for a, _, _ in cands])
        if pick is not None:
            cands, pret = [x for x in cands if x[0] == pick[0]], pick
    if len(cands) != 1:
        out.pending[sym] = (f"{what}: {n} distinct action ids indexing a ROM {{text, func}} table whose texts include "
                            f"{list(required)}; {len(cands)} candidate(s) " + _cands([a for a, _, _ in cands]))
        return None
    addr, base, texts = cands[0]
    out.pending.pop(sym, None)
    out.add(sym, addr, n,
            f"{what}: {n} (sMenu entry count) distinct u8 action ids at 0x{addr:08X}, each indexing the ROM table of "
            f"{{text, func}} entries at 0x{base:08X}; texts {texts}; 1 candidate", *([pret[1]] if pret else []))
    return texts, base


def _menu_cursor(c: EmuClient, out: Found, sym: str, what: str, smenu: int | None, start: int | None) -> int | None:
    """Cursor byte by Down/Up (Up/Down at the last entry), preferring sMenu.cursorPos when it is one."""
    m = read_smenu(c, smenu) if smenu is not None else None
    at_end = m is not None and m["cursor"] >= m["max"]
    cands = _cycle(c, "Up", "Down", -1, start) if at_end else _cycle(c, "Down", "Up", 1, start)
    pick = None
    if smenu is not None and smenu + SMENU_CURSOR in cands:
        pick, why = smenu + SMENU_CURSOR, f"it is sMenu.cursorPos (sMenu 0x{smenu:08X} + 2)"
    elif len(cands) == 1:
        pick, why = cands[0], "the only candidate"
    if pick is None:
        out.pending[sym] = f"{what} cursor byte +/-1 on Down/Up, restored; " + _cands(cands)
        return None
    out.pending.pop(sym, None)
    out.add(sym, pick, 1, f"{what}: u8 +1 on Down and back on Up (2 cycles), {why}; {len(cands)} candidate(s)")
    return pick


def _move_to(c: EmuClient, cursor: int, texts: list[str], want: str) -> bool:
    """Up/Down until the cursor sits on the entry whose text is ``want`` (never A)."""
    if want not in texts or texts.count(want) != 1:
        return False
    target = texts.index(want)
    for _ in range(len(texts) + 1):
        cur = _byte(c, cursor)
        if cur == target:
            return True
        _tap(c, "Down" if cur < target else "Up", 30)
    return _byte(c, cursor) == target


def _party_cursor(c: EmuClient, out: Found, count: int) -> int | None:
    """Party-menu slot byte: follows 0..count-1 on Down, reads a value >= count on CANCEL and wraps to 0.
    Starts and ends on slot 0. Candidates are the bytes +1 on Down, back on Up; with one Pokémon Down goes straight to
    CANCEL (+CANCEL_SLOT), and a byte that goes +1 is the CANCEL ball sprite's animation number."""
    step = CANCEL_SLOT if count == 1 else 1
    cands = _cycle(c, "Down", "Up", step, 0)
    seq: dict[int, list[int]] = {a: [_byte(c, a)] for a in cands}
    for _ in range(count + 1):                      # slot 0 -> ... -> CANCEL -> slot 0
        _tap(c, "Down", 20)
        for a in cands:
            seq[a].append(_byte(c, a))
    good = [a for a, s in seq.items()
            if s[:count] == list(range(count)) and s[count] >= count and s[count + 1] == 0]
    if len(good) != 1:
        out.pending["gPartyMenuCursor"] = (f"party slot byte: 0..{count - 1} on Down, >= {count} on CANCEL, 0 after wrap; "
                                           f"{len(cands)} cycling candidate(s), {len(good)} fit; " + _cands(cands))
        return None
    a = good[0]
    out.pending.pop("gPartyMenuCursor", None)
    out.add("gPartyMenuCursor", a, 1,
            f"party menu: u8 +{step} on Down and back on Up (2 cycles), reads {seq[a]} over Down x{count + 1} "
            f"(slots 0..{count - 1}, CANCEL, wrap); {len(cands)} cycling candidate(s), the only one that "
            f"leaves 0..{count - 1} on CANCEL")
    return a


PTR_SCAN = 128                  # bytes either side of gPartyMenuCursor searched for the party menu's heap pointer
ACTIONS_MAX = 64                # largest offset of the actions array inside the struct
ACTIONS_LEN = 8                 # PartyMenuInternal {.., u8 actions[8]; u8 numActions; ..}


def _internal_ptrs(c: EmuClient, out: Found, cursor: int) -> tuple[list[tuple[int, int]], str]:
    """``(word address, EWRAM pointer)`` within PTR_SCAN of gPartyMenuCursor; only pret's sPartyMenuInternal word when
    the ROM has symbols and it is one of them."""
    lo = (cursor - PTR_SCAN) & ~3
    raw = c.read(lo, 2 * PTR_SCAN + 4)
    words = [(lo + i, struct.unpack_from("<I", raw, i)[0]) for i in range(0, len(raw) - 3, 4)]
    words = [(a, p) for a, p in words if EWRAM[0] <= p < EWRAM[0] + EWRAM[1]]
    pret, addrs = pret_addrs(out.sha1, "sPartyMenuInternal")
    named = [w for w in words if w[0] in addrs]
    if len(named) == 1:
        return named, f"pret symbols {out.sha1.lower()}: {pret}"
    return words, ""


def _actions_by_pointer(c: EmuClient, out: Found, cursor: int, cands: list[int], n: int = 0,
                        profile=None) -> tuple[int, str] | None:
    """Tie-break for sPartySubmenuActions: the candidate that the party menu's heap pointer lands 0..ACTIONS_MAX
    after (the array is PartyMenuInternal.actions). Exactly one candidate must be hit; of several, the one whose
    pointer is an allocated heap block's data and whose numActions reads the ``n`` entries."""
    words, why = _internal_ptrs(c, out, cursor)
    hit = sorted({a for _, p in words for a in cands if 0 <= a - p < ACTIONS_MAX})
    if len(hit) > 1 and n:
        heads = heap_headers(snapshot(c, (EWRAM,))[EWRAM[0]], profile)
        words = [(w, p) for w, p in words if heads.get(p - 16, (0, 0))[0]]
        hit = [a for a in hit if any(0 <= a - p < ACTIONS_MAX for _, p in words) and _byte(c, a + ACTIONS_LEN) == n]
    if len(hit) != 1:
        return None
    ptrs = [f"0x{w:08X} -> 0x{p:08X}" for w, p in words if 0 <= hit[0] - p < ACTIONS_MAX]
    return hit[0], (f"{len(cands)} candidates; the only one an EWRAM pointer near gPartyMenuCursor lands 0..{ACTIONS_MAX} "
                    f"before (PartyMenuInternal.actions): {', '.join(ptrs)}" + (f" ({why})" if why else ""))


def _party_internal(c: EmuClient, out: Found, cursor: int, actions: int) -> bool:
    """sPartyMenuInternal: the EWRAM pointer (near gPartyMenuCursor) to the heap struct whose actions[] array is
    sPartySubmenuActions. Needed because that array moves with the heap (in a battle, and per map: tides-04 item 95,
    a Pokémon Center): the menu driver reads pointer + layouts.PartyMenuInternal.actions every time and never the
    field address, which stays as evidence only. Exactly one candidate must fit."""
    words, why = _internal_ptrs(c, out, cursor)
    hits = [(a, p) for a, p in words if 0 <= actions - p < ACTIONS_MAX]
    if len(hits) != 1:
        out.pending["sPartyMenuInternal"] = (f"party menu internal pointer: {len(hits)} u32 within {PTR_SCAN} bytes of "
                                             f"gPartyMenuCursor point 0..{ACTIONS_MAX} bytes before sPartySubmenuActions "
                                             f"0x{actions:08X}; need exactly 1")
        return False
    addr, ptr = hits[0]
    out.pending.pop("sPartyMenuInternal", None)
    out.add("sPartyMenuInternal", addr, 4,
            f"EWRAM pointer 0x{ptr:08X} at {addr - cursor:+d} bytes from gPartyMenuCursor; the only one of "
            f"{PTR_SCAN // 2} words that lands 0..{ACTIONS_MAX} before sPartySubmenuActions 0x{actions:08X} "
            f"(offset {actions - ptr})", *([why] if why else []))
    out.layouts["PartyMenuInternal"] = {"actions": actions - ptr}
    out.symbols["sPartySubmenuActions"].evidence.append(
        f"a heap field (PartyMenuInternal.actions, block 0x{ptr:08X} on this map): evidence only, never read; the "
        "submenu is read through sPartyMenuInternal + layouts.PartyMenuInternal.actions")
    return True


def _bag_symbols(c: EmuClient, out: Found) -> str:
    """Verify the battle bag's pocket/cursor bytes follow the field bag's keys. Returns the note."""
    pk, cu = out.symbols.get("gBagPosition.pocket"), out.symbols.get("gBagPosition.cursor")
    if pk is None or cu is None:
        out.pending["field_bag.cursor"] = "needs gBagPosition.pocket/cursor (run battle_bag); not verified in the field bag"
        return "gBagPosition.pocket/cursor absent from the profile"
    p_ok = pk.addr in _cycle(c, "Right", "Left", 1, None) or pk.addr in _cycle(c, "Left", "Right", -1, None)
    c_ok = cu.addr in _cycle(c, "Down", "Up", 1, None) or cu.addr in _cycle(c, "Up", "Down", -1, None)
    if p_ok and c_ok:
        out.pending.pop("field_bag.cursor", None)
        return "gBagPosition.pocket/cursor follow Right/Left and Down/Up in the field bag (shared with the battle bag)"
    out.pending["field_bag.cursor"] = (f"gBagPosition.pocket {'follows' if p_ok else 'does NOT follow'} Right/Left and "
                                       f"cursor {'follows' if c_ok else 'does NOT follow'} Down/Up in the field bag")
    return "bag position bytes did not all follow"


def step_field_menus(c: EmuClient, out: Found, rom: RomImage | None, profile=None) -> bool:
    missing = [n for n in NEEDS if n not in out.symbols]
    if "overworld" not in out.mode_signatures:
        missing.append("mode_signatures.overworld")
    if rom is None:
        missing.append("a ROM")
    if missing:
        out.pending["field_menus"] = f"needs {', '.join(missing)} (run the earlier discovery steps); pressed nothing"
        return False
    if not _overworld_idle(c, out):
        out.pending["field_menus"] = ("not standing in the unlocked overworld (callback2 is not the overworld signature, or "
                                      "sLockFieldControls is set: a dialogue/script/menu is up); pressed nothing")
        return False
    out.pending.pop("field_menus", None)
    data = _rom_bytes(rom)
    ok = step_avatar(c, out, data)
    if not _overworld_idle(c, out):
        out.pending["field_menus"] = "the overworld was not stable after the avatar turn; menus not opened"
        return False
    gm, over = out.symbols["gMain"].addr + 4, out.mode_signatures["overworld"]
    smenu = out.symbols["sMenu"].addr
    notes: dict[str, str] = {}
    fm: dict = out.layouts.setdefault("FieldMenus", {})
    try:
        ok = _drive_menus(c, out, data, gm, over, smenu, fm, notes, profile) and ok
    finally:
        back = back_to_overworld(c, out)
    if not back:
        out.pending["field_menus.exit"] = (f"B x{BACK_PRESSES} did not return to a stable unlocked overworld; "
                                           "left as is: close the menu by hand")
        ok = False
    else:
        out.pending.pop("field_menus.exit", None)
    out.layouts["FieldMenus.evidence"] = notes
    return ok


def _drive_menus(c: EmuClient, out: Found, data: bytes, gm: int, over: int, smenu: int,
                 fm: dict, notes: dict, profile=None) -> bool:
    ok = True
    _tap(c, "Start", UI_WAIT)
    m = read_smenu(c, smenu)
    opened = _u32(c, gm) == over and _lock(c, out) == 1 and window_open(c, out, m["window"]) is not False
    if not opened:
        out.pending["start_menu"] = "START did not open a menu (sLockFieldControls stayed 0 or the menu window is closed)"
        return False
    n = m["max"] - m["min"] + 1
    # 1.15.2's code reaches the list from a neighbour's address (section anchors): no literal, so its last entry pins it
    got = _entries(c, out, data, ("POKéMON", "BAG"), n, "sStartMenuActions", "start menu", static=True,
                   fallback={"last": "EXIT"})
    if got is None:
        return False
    texts, base = got
    fm["start_menu_entries"] = texts
    fm["start_menu_items_table"] = base
    cursor = _menu_cursor(c, out, "gStartMenuCursor", "start menu", smenu, None)
    if cursor is None:
        return False
    out.mode_signatures["start_menu"] = over
    out.pending.pop("mode_signatures.start_menu", None)
    notes["start_menu"] = ("shares the overworld callback2 (the menu is a field task): open = callback2 == overworld AND "
                           f"sLockFieldControls == 1 AND gWindows[sMenu.windowId] != 0xFF AND sMenu count {n} == "
                           "len(sStartMenuActions texts)")
    notes["start_menu_entries"] = (f"read from ROM table 0x{base:08X} through the action id array; the player-name "
                                   "entry's table text is empty (the name is drawn from SaveBlock2)")

    # POKéMON -> party menu
    if not _move_to(c, cursor, texts, "POKéMON"):
        out.pending["party_menu"] = "could not put the start-menu cursor on POKéMON; A not pressed"
        return False
    _tap(c, "A", 60)
    party_cb2 = _wait_leave(c, gm, over)
    if party_cb2 is None:
        out.pending["party_menu"] = "callback2 did not leave the overworld after A on POKéMON; nothing more pressed"
        return False
    out.mode_signatures["party_menu"] = party_cb2
    out.pending.pop("mode_signatures.party_menu", None)
    notes["party_menu"] = f"callback2 0x{party_cb2:08X} after A on the start-menu entry whose text is POKéMON"
    count = _byte(c, out.symbols["gPlayerPartyCount"].addr)
    pcur = _party_cursor(c, out, count) if count else None
    if pcur is None:
        ok = False
    if pcur is not None and _byte(c, pcur) == 0 and _u32(c, gm) == party_cb2:
        _tap(c, "A", 60)                                        # slot 1: opens its action submenu, nothing else
        sm = read_smenu(c, smenu)
        n2 = sm["max"] - sm["min"] + 1
        want = ("SUMMARY", "SWITCH", "CANCEL") if count > 1 else ("SUMMARY", "CANCEL")   # one Pokémon: no SWITCH entry
        got2 = _entries(c, out, data, want, n2, "sPartySubmenuActions", "party submenu",
                        last="CANCEL", resolve=lambda cs: _actions_by_pointer(c, out, pcur, cs, n2, profile))
        if got2 is None:
            ok = False
        else:
            texts2, base2 = got2
            fm["party_submenu_entries"] = texts2
            if not _party_internal(c, out, pcur, out.symbols["sPartySubmenuActions"].addr):
                ok = False                                      # the field menus cannot read the submenu without it
            fm["party_submenu_items_table"] = base2
            if _menu_cursor(c, out, "gPartySubmenuCursor", "party submenu", smenu, 0) is None:
                ok = False
            out.mode_signatures["party_submenu"] = _u32(c, gm)
            out.pending.pop("mode_signatures.party_submenu", None)
            notes["party_submenu"] = ("same callback2 as the party menu (a task-driven window over it): open = party callback2 "
                                      f"AND gWindows[sMenu.windowId] != 0xFF AND sMenu count {n2}; entries read from ROM "
                                      f"table 0x{base2:08X}")
            _tap(c, "B", 60)                                    # close the submenu, stay on the party screen
    else:
        out.pending["party_submenu"] = "party cursor not confirmed on slot 1; A not pressed"
        ok = False
    for _ in range(BACK_PRESSES):                               # submenu (if a step failed with it open) -> party -> start menu
        _tap(c, "B", 90)
        if _u32(c, gm) == over:
            break
    if _u32(c, gm) == over and _lock(c, out) == 0:
        _tap(c, "Start", UI_WAIT)                               # B went past the start menu: reopen it
    if _u32(c, gm) != over or _lock(c, out) != 1:
        out.pending["field_bag"] = "B from the party menu did not return to the open start menu; BAG not tried"
        return False

    # BAG -> field bag
    if not _move_to(c, cursor, texts, "BAG"):
        out.pending["field_bag"] = "could not put the start-menu cursor on BAG; A not pressed"
        return False
    _tap(c, "A", 60)
    bag_cb2 = _wait_leave(c, gm, over)
    if bag_cb2 is None:
        out.pending["field_bag"] = "callback2 did not leave the overworld after A on BAG; nothing more pressed"
        return False
    out.mode_signatures["field_bag"] = bag_cb2
    out.pending.pop("mode_signatures.field_bag", None)
    battle_bag = out.mode_signatures.get("bag")
    shared = battle_bag == bag_cb2
    pos = out.symbols.get("gBagPosition")
    if pos is not None:
        fm["field_bag_callback"] = _u32(c, pos.addr)             # BagPosition.bagCallback: where the field bag returns
    notes["field_bag"] = (f"callback2 0x{bag_cb2:08X} after A on BAG; "
                          + ("the same as mode_signatures.bag (the battle bag): told apart by BagPosition.bagCallback "
                             "(layouts.FieldMenus.field_bag_callback) at gBagPosition+0" if shared
                             else f"differs from mode_signatures.bag 0x{(battle_bag or 0):08X}"))
    notes["field_bag.cursor"] = _bag_symbols(c, out)
    if "field_bag.cursor" in out.pending:
        ok = False
    return ok
