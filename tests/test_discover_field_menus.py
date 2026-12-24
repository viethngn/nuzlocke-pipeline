"""The `field_menus` discovery step against a simulated overworld / start menu / party menu / bag."""
import struct

from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import EWRAM, IWRAM, Found
from pipeline.rom.discover.field_menus import (
    find_action_lists, find_player_avatar, step_avatar, step_field_menus, table_bases,
)
from pipeline.rom.profile import Symbol
from pipeline.world.rom_image import ROM_BASE, RomImage

EW, IW = EWRAM[0], IWRAM[0]
GMAIN, LOCK = IW + 0x14B4, IW + 0x0644
SMENU, GWIN, OBJS = EW + 0x18AD4, EW + 0x3B9C0, EW + 0x564C
AVATAR, PARTY_N, PARTY_CUR = EW + 0x588C, EW + 0x19C1D, EW + 0x1996D
BAGPOS, START_LIST, SUB_LIST = EW + 0xB0EC, EW + 0x1D334, EW + 0x1D82F
CB_OVER, CB_PARTY, CB_BAG = 0x08179791, 0x0817DE91, 0x0814E8D9
START_TBL, SUB_TBL, LITERALS, STRINGS = 0x2000, 0x2200, 0x3000, 0x1000
START_TEXTS = ["POKéDEX", "POKéMON", "BAG", "POKéNAV", "", "SAVE", "OPTION", "DEXNAV"]
SUB_TEXTS = ["SUMMARY", "SWITCH", "FOLLOWER", "ITEM", "POKéDEX", "CANCEL"]


def make_rom(start_texts=START_TEXTS) -> RomImage:
    rom = bytearray(0x4000)
    pos = STRINGS

    def put(texts, tbl):
        nonlocal pos
        for i, t in enumerate(texts):
            raw = encode_text(t)
            pos += 4
            rom[pos:pos + len(raw)] = raw
            struct.pack_into("<II", rom, tbl + 8 * i, ROM_BASE + pos, ROM_BASE + 0x100 + 2 * i + 1)
            pos += len(raw)
    rom[STRINGS:STRINGS + 4] = b"\xff" * 4
    put(start_texts, START_TBL)
    put(SUB_TEXTS, SUB_TBL)
    # code literal pools: the tables and the standalone start-menu array are referenced by address
    struct.pack_into("<III", rom, LITERALS, ROM_BASE + START_TBL, ROM_BASE + SUB_TBL, START_LIST)
    return RomImage.from_bytes(bytes(rom))


class Sim:
    """Overworld -> START menu -> POKéMON party -> slot submenu, and BAG; every press is logged."""

    def __init__(self, start_ids=(0, 1, 2, 7, 4, 5, 6), sub_ids=(0, 1, 3, 5), party=2, lock=0, bad_turn=False):
        self.ew, self.iw = bytearray(0x40000), bytearray(0x8000)
        self.screen, self.cursor, self.party_n = "over", 4, party
        self.start_ids, self.sub_ids = list(start_ids), list(sub_ids)
        self.facing, self.turn_left, self.log, self.bad = 4, 0, [], []
        self.pocket, self.bagcur, self.pcur = 1, 0, 0
        self.bad_turn = bad_turn
        self.ew[PARTY_N - EW] = party
        for i in range(16):
            struct.pack_into("<I", self.ew, OBJS - EW + 36 * i, 0 if i else (1 | (1 << 16)))
            if i:
                self.ew[OBJS - EW + 36 * i + 8:OBJS - EW + 36 * i + 11] = b"\xff\xff\xff"
        self.ew[AVATAR - EW] = 0x21
        self.lock = lock
        self.sync()

    # -- bridge ---------------------------------------------------------------
    def sync(self):
        cb2 = {"over": CB_OVER, "start": CB_OVER, "party": CB_PARTY, "sub": CB_PARTY, "bag": CB_BAG}[self.screen]
        struct.pack_into("<II", self.iw, GMAIN - IW, 0, cb2)
        self.iw[LOCK - IW] = 1 if self.screen in ("start", "party", "sub", "bag") or self.lock else 0
        for i in range(32):
            self.ew[GWIN - EW + 12 * i] = 0xFF
        sm = self.ew
        n, win = {"start": (len(self.start_ids), 1), "sub": (len(self.sub_ids), 8)}.get(self.screen, (0, 0))
        if self.screen in ("start", "sub"):
            self.ew[GWIN - EW + 12 * win] = 0
            sm[SMENU - EW + 2] = self.cursor
            sm[SMENU - EW + 3], sm[SMENU - EW + 4], sm[SMENU - EW + 5] = 0, n - 1, win
        self.ew[START_LIST - EW:START_LIST - EW + len(self.start_ids)] = bytes(self.start_ids)
        if self.screen == "sub":
            self.ew[SUB_LIST - EW:SUB_LIST - EW + len(self.sub_ids)] = bytes(self.sub_ids)
        self.ew[PARTY_CUR - EW] = self.pcur
        struct.pack_into("<I", self.ew, PARTY_CUR - 13 - EW, SUB_LIST - 15)     # sPartyMenuInternal -> heap struct
        self.ew[AVATAR - EW + 2] = 1 if self.turn_left > 0 else 0
        self.ew[OBJS - EW + 24] = 0x20 | self.facing
        self.ew[BAGPOS - EW + 5], self.ew[BAGPOS - EW + 10] = self.pocket, self.bagcur
        struct.pack_into("<I", self.ew, BAGPOS - EW, 0x08179C41)

    def advance(self, n):
        self.turn_left = max(0, self.turn_left - n)
        self.sync()
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        self.log.append((k, self.screen, self.cursor if self.screen != "party" else self.pcur))
        s = self.screen
        if s == "over":
            codes = {"Down": 1, "Up": 2, "Left": 3, "Right": 4}
            if k == "Start":
                self.screen, self.cursor = "start", 4
            elif k in codes and codes[k] != self.facing:
                self.facing, self.turn_left = codes[k], 3
        elif s == "start":
            texts = [START_TEXTS[i] for i in self.start_ids]
            if k == "Down":
                self.cursor = min(self.cursor + 1, len(texts) - 1)
            elif k == "Up":
                self.cursor = max(self.cursor - 1, 0)
            elif k == "B":
                self.screen = "over"
            elif k == "A":
                if texts[self.cursor] == "POKéMON":
                    self.screen, self.pcur = "party", 0
                elif texts[self.cursor] == "BAG":
                    self.screen = "bag"
                else:
                    self.bad.append(texts[self.cursor])
        elif s == "party":
            if k in ("Down", "Up"):
                slots = list(range(self.party_n)) + [7]
                self.pcur = slots[(slots.index(self.pcur) + (1 if k == "Down" else -1)) % len(slots)]
            elif k == "B":
                self.screen, self.cursor = "start", 1
            elif k == "A":
                if self.pcur == 0:
                    self.screen, self.cursor = "sub", 0
                else:
                    self.bad.append(f"party slot {self.pcur}")
        elif s == "sub":
            if k == "Down":
                self.cursor = min(self.cursor + 1, len(self.sub_ids) - 1)
            elif k == "Up":
                self.cursor = max(self.cursor - 1, 0)
            elif k == "B":
                self.screen = "party"
            elif k == "A":
                self.bad.append("submenu")
        elif s == "bag":
            if k == "Right":
                self.pocket += 1
            elif k == "Left":
                self.pocket -= 1
            elif k == "Down":
                self.bagcur += 1
            elif k == "Up":
                self.bagcur -= 1
            elif k == "B":
                self.screen = "start"
            elif k == "A":
                self.bad.append("bag item")
        self.sync()
        return 0

    def read(self, addr, n):
        return self.read_many([(addr, n)])[0]

    def read_many(self, rs):
        out = []
        for a, n in rs:
            mem, base = (self.ew, EW) if a < IW else (self.iw, IW)
            out.append(bytes(mem[a - base:a - base + n]))
        return out


def found() -> Found:
    out = Found()
    out.symbols.update({
        "gMain": Symbol(GMAIN, 1084, ["t"]), "sMenu": Symbol(SMENU, 12, ["t"]),
        "gObjectEvents": Symbol(OBJS, 576, ["t"]), "gPlayerPartyCount": Symbol(PARTY_N, 1, ["t"]),
        "sLockFieldControls": Symbol(LOCK, 1, ["t"]), "gWindows": Symbol(GWIN, 384, ["t"]),
        "gBagPosition.pocket": Symbol(BAGPOS + 5, 1, ["t"]), "gBagPosition.cursor": Symbol(BAGPOS + 10, 2, ["t"]),
        "gBagPosition": Symbol(BAGPOS, 28, ["t"]),
    })
    out.mode_signatures = {"overworld": CB_OVER, "battle": 0x08080549, "bag": CB_BAG}
    return out


def pressed(sim, key, screen=None):
    return [e for e in sim.log if e[0] == key and (screen is None or e[1] == screen)]


def test_field_menus_records_signatures_cursors_and_texts():
    c, out = Sim(), found()
    assert step_field_menus(c, out, make_rom()), out.pending
    ms = out.mode_signatures
    assert ms["start_menu"] == CB_OVER and ms["party_menu"] == CB_PARTY and ms["party_submenu"] == CB_PARTY
    assert ms["field_bag"] == CB_BAG
    assert out.symbols["gStartMenuCursor"].addr == SMENU + 2
    assert out.symbols["gPartyMenuCursor"].addr == PARTY_CUR
    assert out.symbols["gPartySubmenuCursor"].addr == SMENU + 2
    assert out.symbols["sStartMenuActions"].addr == START_LIST
    assert out.symbols["sPartySubmenuActions"].addr == SUB_LIST
    assert "0, 1, 7" not in str(out.layouts)           # texts, not ids, are stored
    fm = out.layouts["FieldMenus"]
    assert fm["start_menu_entries"] == ["POKéDEX", "POKéMON", "BAG", "DEXNAV", "", "SAVE", "OPTION"]
    assert fm["party_submenu_entries"] == ["SUMMARY", "SWITCH", "ITEM", "CANCEL"]
    assert fm["field_bag_callback"] == 0x08179C41
    assert out.symbols["sPartyMenuInternal"].addr == PARTY_CUR - 13 and out.symbols["sPartyMenuInternal"].evidence
    assert out.layouts["PartyMenuInternal"] == {"actions": 15}
    assert "shared with the battle bag" in out.layouts["FieldMenus.evidence"]["field_bag.cursor"]
    assert all(out.symbols[n].evidence for n in ("gStartMenuCursor", "gPartyMenuCursor", "gPartySubmenuCursor"))


def test_a_pressed_only_on_matching_text_and_party_slot_one():
    c, out = Sim(), found()
    step_field_menus(c, out, make_rom())
    assert c.bad == []                                  # never SAVE/OPTION/NAME, a party slot 2, an item
    a_presses = [(s, cur) for k, s, cur in c.log if k == "A"]
    assert a_presses == [("start", 1), ("party", 0), ("start", 2)]      # POKéMON, slot 1, BAG
    assert c.screen == "over" and c.iw[LOCK - IW] == 0 and c.facing == 4   # B'd out, facing restored


def test_avatar_found_by_turn_and_surf_bit_unconfirmed():
    c, out = Sim(), found()
    step_field_menus(c, out, make_rom())
    assert out.symbols["gPlayerAvatar"].addr == AVATAR
    pa = out.layouts["PlayerAvatar"]
    assert pa["flags_off"] == 0 and pa["surf_bit"] == 0x08 and pa["surf_bit_confirmed"] is False
    assert "0 -> 1 -> 0" in out.symbols["gPlayerAvatar"].evidence[0]


def test_preconditions_block_dialogue_and_missing_symbols():
    c, out = Sim(lock=1), found()
    assert not step_field_menus(c, out, make_rom())
    assert c.log == [] and "field_menus" in out.pending and "start_menu" not in out.mode_signatures
    out2 = found()
    del out2.symbols["sMenu"]
    c2 = Sim()
    assert not step_field_menus(c2, out2, make_rom()) and c2.log == []
    assert "sMenu" in out2.pending["field_menus"]
    out3 = found()
    c3 = Sim()
    assert not step_field_menus(c3, out3, None) and c3.log == [] and "ROM" in out3.pending["field_menus"]


def test_no_a_when_the_start_menu_has_no_matching_text():
    c, out = Sim(), found()
    rom = make_rom(["POKéDEX", "POKéNAV", "BAG2", "", "SAVE", "OPTION", "DEXNAV", "EXIT"])
    assert not step_field_menus(c, out, rom)
    assert pressed(c, "A") == [] and "sStartMenuActions" in out.pending
    assert c.screen == "over"                            # B'd back out


def test_find_action_lists_skips_counter_ramps_and_unreferenced_tables():
    rom = make_rom()
    data = rom.bytes_at(ROM_BASE, len(rom))
    ew = bytearray(0x40000)
    ew[0x100:0x120] = bytes(range(32))                   # a counter table is not a menu
    ew[0x900:0x907] = bytes([0, 1, 2, 7, 4, 5, 6])       # a list, but its address is no code literal
    ew[START_LIST - EW:START_LIST - EW + 7] = bytes([0, 1, 2, 7, 4, 5, 6])
    got = find_action_lists(bytes(ew), data, 7, ("POKéMON", "BAG"))
    addrs = {a for a, _, _ in got}
    assert {EW + 0x900, START_LIST} <= addrs and not any(EW + 0x100 <= a < EW + 0x120 for a in addrs)
    static = find_action_lists(bytes(ew), data, 7, ("POKéMON", "BAG"), static=True)
    assert [a for a, _, _ in static] == [START_LIST]
    assert table_bases(data, "POKéMON")


def test_find_player_avatar_needs_the_running_state_flash():
    base = EW
    idle = {base: bytearray(0x100)}
    idle[base][0x40] = 0x21
    mid = {base: bytearray(idle[base])}
    mid[base][0x42] = 1
    final = {base: bytes(idle[base])}
    assert find_player_avatar({base: bytes(idle[base])}, [{base: bytes(mid[base])}], final) == [base + 0x40]
    assert find_player_avatar({base: bytes(idle[base])}, [{base: bytes(idle[base])}], final) == []


def test_party_menu_internal_pointer_must_be_unique_and_matching():
    c, out = Sim(), found()
    orig = c.sync
    c.sync = lambda: (orig(), struct.pack_into("<I", c.ew, PARTY_CUR - 21 - EW, SUB_LIST - 4), None)[-1]
    step_field_menus(c, out, make_rom())
    assert "sPartyMenuInternal" not in out.symbols and "2 u32" in out.pending["sPartyMenuInternal"]
    assert "PartyMenuInternal" not in out.layouts


# -- pointer tie-break for sPartySubmenuActions, failure path, avatar turn key -------------------
VANILLA_SHA1 = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"
VANILLA_PTR_WORD = 0x0203CEC4                           # pret sPartyMenuInternal


class Mem:
    """Just enough client for the EWRAM reads the pointer scan makes."""

    def __init__(self):
        self.ew = bytearray(0x40000)

    def put(self, addr, fmt, *v):
        struct.pack_into(fmt, self.ew, addr - EW, *v)

    def read(self, addr, n):
        return bytes(self.ew[addr - EW:addr - EW + n])


def _vanilla_mem():
    m = Mem()
    real = 0x0203A5D0
    m.put(VANILLA_PTR_WORD, "<I", real)
    return m, real + 15, [0x02021782, 0x0203737A, real + 15]


def test_pointer_route_vanilla_uses_only_pret_word_and_picks_the_real_actions():
    from pipeline.rom.discover.field_menus import _actions_by_pointer
    m, real, cands = _vanilla_mem()
    cursor = VANILLA_PTR_WORD + 13
    m.put(VANILLA_PTR_WORD - 40, "<I", 0x0203737A - 4)                # an unrelated EWRAM pointer landing on a decoy
    out = Found()
    out.sha1 = VANILLA_SHA1
    got = _actions_by_pointer(m, out, cursor, cands)
    assert got is not None and got[0] == real and "pret symbols" in got[1]
    out.sha1 = ""                                           # no symbols: both pointers count, two hits -> undecided
    assert _actions_by_pointer(m, out, cursor, cands) is None


def test_pointer_route_without_symbols_needs_exactly_one_landing():
    from pipeline.rom.discover.field_menus import _actions_by_pointer
    m, real, cands = _vanilla_mem()
    cursor = VANILLA_PTR_WORD + 13
    out = Found()
    got = _actions_by_pointer(m, out, cursor, cands)
    assert got is not None and got[0] == real and "pret" not in got[1]
    m.put(VANILLA_PTR_WORD + 32, "<I", 0x0203737A - 64)               # 64 bytes before: out of the 0..63 window
    assert _actions_by_pointer(m, out, cursor, cands)[0] == real
    m.put(VANILLA_PTR_WORD + 32, "<I", 0x0203737A - 63)               # in window: a second candidate is hit
    assert _actions_by_pointer(m, out, cursor, cands) is None


def _with_decoys(c, decoys, extra_ptr=None):
    orig = c.sync

    def sync():
        orig()
        for a in decoys:
            c.ew[a - EW:a - EW + len(c.sub_ids)] = bytes(c.sub_ids)
        if extra_ptr:
            struct.pack_into("<I", c.ew, PARTY_CUR - 21 - EW, extra_ptr)
    c.sync = sync
    c.sync()
    return c


def test_submenu_actions_picked_by_pointer_among_decoys_without_symbols():
    c, out = _with_decoys(Sim(), [0x02021782, 0x0203737A]), found()
    assert step_field_menus(c, out, make_rom()), out.pending
    assert out.symbols["sPartySubmenuActions"].addr == SUB_LIST
    assert out.layouts["PartyMenuInternal"] == {"actions": 15} and c.bad == []


def test_submenu_actions_stay_pending_when_a_decoy_pointer_lands_on_a_second_candidate():
    decoy = EW + 0x2782
    c, out = _with_decoys(Sim(), [decoy], extra_ptr=decoy - 4), found()
    step_field_menus(c, out, make_rom())
    assert "sPartySubmenuActions" not in out.symbols and "3 candidate" in out.pending["sPartySubmenuActions"] \
        or "2 candidate" in out.pending["sPartySubmenuActions"]
    assert "submenu" not in c.bad


def test_single_candidate_never_consults_the_pointer_route(monkeypatch):
    from pipeline.rom.discover import field_menus
    monkeypatch.setattr(field_menus, "_actions_by_pointer", lambda *a: 1 / 0)
    c, out = Sim(), found()
    assert step_field_menus(c, out, make_rom()), out.pending
    assert out.symbols["sPartySubmenuActions"].addr == SUB_LIST


class FailSim(Sim):
    """B from the party menu can leave the start menu too; B from the submenu can need a second press."""

    def __init__(self, *a, party_b_to_over=False, sub_b_ignored=0, **kw):
        super().__init__(*a, **kw)
        self.party_b_to_over, self.sub_b_ignored = party_b_to_over, sub_b_ignored

    def press(self, seq):
        k = seq[0].keys[0]
        if k == "B" and self.screen == "sub" and self.sub_b_ignored:
            self.sub_b_ignored -= 1
            self.log.append((k, self.screen, self.cursor))
            return 0
        if k == "B" and self.screen == "party" and self.party_b_to_over:
            self.log.append((k, self.screen, self.pcur))
            self.screen = "over"
            self.sync()
            return 0
        return super().press(seq)


def test_failed_submenu_step_backs_out_with_b_only_and_still_tries_bag():
    decoy = EW + 0x2782                                     # ambiguous actions: the step fails with the submenu open
    c = _with_decoys(FailSim(), [decoy], extra_ptr=decoy - 4)
    out = found()
    step_field_menus(c, out, make_rom())
    assert "sPartySubmenuActions" in out.pending and "field_bag" in out.mode_signatures
    a = [(s, cur) for k, s, cur in c.log if k == "A"]
    assert a == [("start", 1), ("party", 0), ("start", 2)] and c.bad == []     # no A in the submenu
    assert [e for e in c.log if e[0] == "B" and e[1] == "sub"] and pressed(c, "Start", "over") == [("Start", "over", 4)]


def test_b_past_the_start_menu_reopens_it_with_one_start_then_bag():
    decoy = EW + 0x2782
    c = _with_decoys(FailSim(party_b_to_over=True, sub_b_ignored=1), [decoy], extra_ptr=decoy - 4)
    out = found()
    step_field_menus(c, out, make_rom())
    starts = [e for e in c.log if e[0] == "Start"]
    assert len(starts) == 2                                 # opening the menu, then once after B went past it
    assert "field_bag" in out.mode_signatures and c.bad == []
    first_party_b = next(i for i, e in enumerate(c.log) if e[0] == "B" and e[1] == "party")
    assert sum(1 for e in c.log[:first_party_b] if e[0] == "B") <= 5 and c.screen == "over"


def test_b_loop_is_bounded_and_no_a_when_the_overworld_never_returns():
    c = FailSim(sub_b_ignored=99)                           # the submenu never closes
    out = found()
    step_field_menus(c, out, make_rom())
    assert sum(1 for e in c.log if e[0] == "B") <= 5 + 1 + 5 + 1       # driver loop + final back_to_overworld
    assert "field_bag" not in out.mode_signatures and "BAG not tried" in out.pending["field_bag"]
    assert c.bad == [] and [e for e in c.log if e[0] == "A"][-1][1] == "party"


class DirSim(Sim):
    """The avatar's facing and movementDirection nibbles are set freely."""

    def __init__(self, face, move, **kw):
        self.move = move
        super().__init__(**kw)
        self.facing = face
        self.sync()

    def sync(self):
        super().sync()
        self.ew[OBJS - EW + 24] = (self.move << 4) | self.facing


import pytest


@pytest.mark.parametrize("face,move,key", [(3, 3, "Down"), (4, 1, "Up"), (1, 1, "Up")])
def test_avatar_turn_key_differs_from_facing_and_movement_direction(face, move, key):
    c, out = DirSim(face, move), found()
    step_field_menus(c, out, make_rom())
    first = next(k for k, s, _ in c.log if k != "Start")
    assert first == key and "gPlayerAvatar" in out.symbols


def test_avatar_without_a_turn_flash_says_to_retry_in_open_ground():
    c, out = Sim(), found()
    orig = c.sync
    c.sync = lambda: (orig(), c.ew.__setitem__(AVATAR - EW + 2, 0))[-1]      # a wall bump: runningState never reads 1
    step_field_menus(c, out, make_rom())
    msg = out.pending["gPlayerAvatar"]
    assert "0 candidates" in msg or "no candidate" in msg or "retry in open ground" in msg
    assert "free to turn in place" in msg and "retry in open ground" in msg


# -- expansion 1.15.2: no literal names the start-menu list (section anchors); an avatar tie ------------------------
def _exit_menu(literal: bool, copy: bool):
    """The start menu ends with EXIT; ``literal``: the ROM names START_LIST; ``copy``: the same ids lie elsewhere too."""
    texts = [t if t != "OPTION" else "EXIT" for t in START_TEXTS]
    data = bytearray(make_rom(texts).bytes_at(ROM_BASE, 0x4000))
    if not literal:
        struct.pack_into("<I", data, LITERALS + 8, 0)
    c, out = Sim(), found()
    if copy:
        c.ew[0x900:0x907] = bytes(c.start_ids)
    step_field_menus(c, out, RomImage.from_bytes(bytes(data)))
    return out


def test_start_menu_list_is_pinned_by_exit_only_without_a_literal():
    assert _exit_menu(literal=False, copy=False).symbols["sStartMenuActions"].addr == START_LIST
    assert _exit_menu(literal=True, copy=True).symbols["sStartMenuActions"].addr == START_LIST     # the literal rule first
    out = _exit_menu(literal=False, copy=True)
    assert "sStartMenuActions" not in out.symbols and "2 candidate" in out.pending["sStartMenuActions"]


FAR = EW + 0x30000


class TwoAvatars(Sim):
    def sync(self):
        super().sync()
        self.ew[FAR - EW:FAR - EW + 3] = self.ew[AVATAR - EW:AVATAR - EW + 3]


@pytest.mark.parametrize("far, near, want", [(3, 1, FAR), (1, 3, AVATAR), (1, 1, AVATAR), (0, 0, AVATAR)])
def test_avatar_tie_goes_to_the_rom_literals_then_to_the_one_after_the_objects(far, near, want):
    c, out = TwoAvatars(), found()
    assert step_avatar(c, out, struct.pack(f"<{far + near}I", *[FAR] * far, *[AVATAR] * near)), out.pending
    assert out.symbols["gPlayerAvatar"].addr == want and "2 candidate(s)" in out.symbols["gPlayerAvatar"].evidence[0]


# -- a party of one; several pointer hits settled by the heap block and numActions ----------------------------------
SPRITE = PARTY_CUR + 0x200


class OneMon(Sim):
    """One Pokémon: Down goes 0 -> 7 (CANCEL), and the CANCEL ball sprite's animation number goes 0 -> 1 with it."""

    def sync(self):
        super().sync()
        self.ew[SPRITE - EW] = 1 if self.pcur == 7 else 0


def test_party_of_one_takes_the_byte_that_goes_to_cancel_and_needs_no_switch():
    c, out = OneMon(party=1, sub_ids=(0, 3, 5)), found()
    assert step_field_menus(c, out, make_rom()), out.pending
    assert out.symbols["gPartyMenuCursor"].addr == PARTY_CUR and "reads [0, 7, 0]" in out.symbols["gPartyMenuCursor"].evidence[0]
    assert out.layouts["FieldMenus"]["party_submenu_entries"] == ["SUMMARY", "ITEM", "CANCEL"] and c.bad == []


def test_party_of_two_still_needs_switch_in_the_submenu():
    c, out = Sim(party=2, sub_ids=(0, 3, 5)), found()
    assert not step_field_menus(c, out, make_rom())
    assert out.symbols["gPartyMenuCursor"].addr == PARTY_CUR and "u8 +1 on Down" in out.symbols["gPartyMenuCursor"].evidence[0]
    assert "sPartySubmenuActions" not in out.symbols and "SWITCH" in out.pending["sPartySubmenuActions"]


@pytest.mark.parametrize("flag, count, settled", [(None, 4, True), (0, 4, True), (1, 5, True), (1, 4, False)],
                         ids=["no_block", "freed", "wrong_count", "both_fit"])
def test_two_pointer_hits_are_settled_by_an_allocated_block_and_the_action_count(flag, count, settled):
    decoy = EW + 0x2780 + 15
    c, out = _with_decoys(Sim(), [decoy], extra_ptr=decoy - 15), found()
    for a, alloc, n in ((SUB_LIST, 1, 4), (decoy, flag, count)):
        if alloc is not None:                               # MemBlock {allocated, magic, size, prev, next} before the struct
            struct.pack_into("<HHIII", c.ew, a - 15 - 16 - EW, alloc, 0xA3A3, 0x100, EW, EW)
        c.ew[a + 8 - EW] = n                                # numActions follows actions[8]
    assert step_field_menus(c, out, make_rom()) is settled, out.pending
    if settled:
        assert out.symbols["sPartySubmenuActions"].addr == SUB_LIST
    else:
        assert "sPartySubmenuActions" not in out.symbols and "2 candidate" in out.pending["sPartySubmenuActions"]
