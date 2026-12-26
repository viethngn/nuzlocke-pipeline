"""The menu driver and party_order / give_item / take_item against a simulated field-menu game."""
import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.menus import MenuDriver, MenuError
from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import EWRAM, IWRAM
from pipeline.rom.profile import Profile, Symbol
from pipeline.state.reader import GameState
from pipeline.world.rom_image import ROM_BASE, RomImage

EW, IW = EWRAM[0], IWRAM[0]
GMAIN, LOCK = IW + 0x14B4, IW + 0x0644
SMENU, GWIN, PARTY_N, PARTY_CUR = EW + 0x18AD4, EW + 0x3B9C0, EW + 0x19C1D, EW + 0x1996D
BAGPOS, START_LIST, SUB_LIST, VAR4 = EW + 0xB0EC, EW + 0x1D334, EW + 0x1D82F, EW + 0x3B124
PINT, ACTIONS_OFF = PARTY_CUR - 13, 15        # sPartyMenuInternal (static pointer) and its actions[] offset
CB_OVER, CB_PARTY, CB_BAG, FIELD_CB, GIVE_CB = 0x08179791, 0x0817DE91, 0x0814E8D9, 0x08179C41, 0x0813AAA1
START_TBL, SUB_TBL, STRINGS = 0x2000, 0x2200, 0x1000
START_TEXTS = ["POKéDEX", "POKéMON", "BAG", "POKéNAV", "", "SAVE", "OPTION", "DEXNAV"]
SUB_TEXTS = ["SUMMARY", "SWITCH", "FOLLOWER", "ITEM", "GIVE", "TAKE", "CANCEL"]
ITEMS = {1: {"id": 1, "name": "Potion", "pocket": "Items"}, 2: {"id": 2, "name": "Antidote", "pocket": "Items"},
         3: {"id": 3, "name": "Poké Ball", "pocket": "Poké Balls"}}


def make_rom() -> RomImage:
    rom, pos = bytearray(0x4000), STRINGS
    rom[pos:pos + 4] = b"\xff" * 4
    for texts, tbl in ((START_TEXTS, START_TBL), (SUB_TEXTS, SUB_TBL)):
        for i, t in enumerate(texts):
            raw = encode_text(t)
            pos += 4
            rom[pos:pos + len(raw)] = raw
            struct.pack_into("<II", rom, tbl + 8 * i, ROM_BASE + pos, ROM_BASE + 0x100 + 2 * i + 1)
            pos += len(raw)
    return RomImage.from_bytes(bytes(rom))


def sym(a, n=4):
    return Symbol(a, n, ["t"])


def make_profile() -> Profile:
    s = {"gMain": sym(GMAIN, 1084), "sMenu": sym(SMENU, 12), "sLockFieldControls": sym(LOCK, 1),
         "gWindows": sym(GWIN, 384), "gStartMenuCursor": sym(SMENU + 2, 1), "gPartySubmenuCursor": sym(SMENU + 2, 1),
         "gPartyMenuCursor": sym(PARTY_CUR, 1), "sStartMenuActions": sym(START_LIST, 7),
         "sPartySubmenuActions": sym(SUB_LIST, 6), "sPartyMenuInternal": sym(PINT, 4), "gPlayerPartyCount": sym(PARTY_N, 1),
         "gStringVar4": sym(VAR4, 1000), "gBagPosition": sym(BAGPOS, 28), "gBagPosition.pocket": sym(BAGPOS + 5, 1),
         "gBagPosition.cursor": sym(BAGPOS + 10, 2)}
    fm = {"start_menu_items_table": ROM_BASE + START_TBL, "party_submenu_items_table": ROM_BASE + SUB_TBL,
          "field_bag_callback": FIELD_CB, "start_menu_entries": [START_TEXTS[i] for i in (0, 1, 2, 7, 4, 5, 6)]}
    bag = {"pockets": {"Items": {"index": 0, "offset": 0, "slots": 10}, "Poké Balls": {"index": 1, "offset": 40, "slots": 4}}}
    return Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols=s,
                   mode_signatures={"overworld": CB_OVER, "party_menu": CB_PARTY, "bag": CB_BAG, "field_bag": CB_BAG},
                   layouts={"FieldMenus": fm, "Bag": bag, "PartyMenuInternal": {"actions": ACTIONS_OFF}})


class Game:
    """Overworld -> start menu -> party -> slot submenu (SWITCH / ITEM -> GIVE|TAKE) -> bag."""

    def __init__(self, held=(0, 0), bag=None, drop=(), heap=SUB_LIST - ACTIONS_OFF):
        self.ew, self.iw = bytearray(0x40000), bytearray(0x8000)
        self.heap = heap                        # the heap PartyMenuInternal block: it moves per map (item 95)
        self.party = [{"p": 0x1000 + i, "held": h} for i, h in enumerate(held)]
        self.bag = bag if bag is not None else {0: [1, 2], 1: [3]}      # pocket index -> item ids in order
        self.screen, self.cur, self.pcur, self.pocket, self.bcur = "over", 0, 0, 0, 0
        self.sub_ids, self.sw_from, self.msg, self.pending = [], None, "", None
        self.log, self.bad, self.drop = [], [], list(drop)
        self.yn = 0                             # swap YES/NO cursor
        self.sync()

    # -- RAM ---------------------------------------------------------------------------
    def _texts(self):
        return [SUB_TEXTS[i] for i in self.sub_ids]

    def sync(self):
        s = self.screen
        cb2 = {"over": CB_OVER, "start": CB_OVER, "party": CB_PARTY, "sub": CB_PARTY, "bag": CB_BAG}.get(s, CB_BAG)
        struct.pack_into("<II", self.iw, GMAIN - IW, 0, cb2)
        self.iw[LOCK - IW] = 0 if s == "over" else 1
        for i in range(32):
            self.ew[GWIN - EW + 12 * i] = 0xFF
        ids = [0, 1, 2, 7, 4, 5, 6]
        self.ew[START_LIST - EW:START_LIST - EW + 7] = bytes(ids)
        n, win = {"start": (7, 1), "sub": (len(self.sub_ids), 8)}.get(s, (2, 3))
        if s in ("start", "sub"):
            self.ew[GWIN - EW + 12 * win] = 0
        if s == "sub":
            self.ew[GWIN - EW + 12 * win + 4] = 2 * n
        elif s == "party":                      # sMenu.windowId is the 2-tile message window, stale but open
            n, win = 2, 8
            self.ew[GWIN - EW + 12 * win:GWIN - EW + 12 * win + 5] = bytes((2, 1, 17, 21, 2))
        if self.pending is not None and self.msg:          # the swap question: a YES/NO, 4 tiles high
            n, win = 2, 3
            self.ew[GWIN - EW + 12 * win] = 0
            self.ew[GWIN - EW + 12 * win + 4] = 4
            self.ew[SMENU - EW + 2:SMENU - EW + 6] = bytes((self.yn, 0, n - 1, win))
        else:
            self.ew[SMENU - EW + 2:SMENU - EW + 6] = bytes((self.cur, 0, n - 1, win))
        struct.pack_into("<I", self.ew, PINT - EW, self.heap)
        act = self.heap + ACTIONS_OFF - EW
        sub = self.sub_ids + [0] * (6 - len(self.sub_ids))
        self.ew[act:act + len(sub)] = bytes(sub)
        self.ew[PARTY_N - EW] = len(self.party)
        if self.sw_from is not None:            # SWITCH: slotId keeps the source, slotId2 follows the cursor
            self.ew[PARTY_CUR - EW], self.ew[PARTY_CUR - EW + 1] = self.sw_from, self.pcur
        else:
            self.ew[PARTY_CUR - EW], self.ew[PARTY_CUR - EW + 1] = self.pcur, 0
        bp = BAGPOS - EW
        struct.pack_into("<I", self.ew, bp, GIVE_CB if self.gives else FIELD_CB)
        self.ew[bp + 5] = self.pocket
        struct.pack_into("<H", self.ew, bp + 8 + 2 * self.pocket, min(self.bcur, 4))
        struct.pack_into("<H", self.ew, bp + 18 + 2 * self.pocket, max(0, self.bcur - 4))
        self.ew[VAR4 - EW:VAR4 - EW + 200] = encode_text(self.msg).ljust(200, b"\xff")

    gives = False

    # -- bridge --------------------------------------------------------------------------
    def advance(self, n):
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        self.log.append((k, self.screen))
        if k in self.drop:
            self.drop.remove(k)
            return 0
        getattr(self, "on_" + self.screen)(k)
        self.sync()
        return 0

    def read(self, a, n):
        return self.read_many([(a, n)])[0]

    def read_many(self, rs):
        out = []
        for a, n in rs:
            mem, base = (self.ew, EW) if a < IW else (self.iw, IW)
            out.append(bytes(mem[a - base:a - base + n]))
        return out

    # -- screens -------------------------------------------------------------------------
    def on_over(self, k):
        if k == "Start":
            self.screen, self.cur = "start", 4

    def on_start(self, k):
        t = [START_TEXTS[i] for i in (0, 1, 2, 7, 4, 5, 6)]
        if k in ("Down", "Up"):
            self.cur = max(0, min(6, self.cur + (1 if k == "Down" else -1)))
        elif k == "B":
            self.screen = "over"
        elif k == "A":
            if t[self.cur] == "POKéMON":
                self.screen, self.pcur = "party", 0
            elif t[self.cur] == "BAG":
                self.screen = "bag"
                self.sort_on_open()
            else:
                self.bad.append(t[self.cur])

    def on_party(self, k):
        slots = list(range(len(self.party))) + [7]
        if k in ("Down", "Up"):
            self.pcur = slots[(slots.index(self.pcur) + (1 if k == "Down" else -1)) % len(slots)]
        elif k == "B":
            if self.sw_from is not None:
                self.sw_from = None
            else:
                self.screen, self.cur = "start", 1
        elif k == "A":
            if self.pcur == 7:
                self.bad.append("party cancel")
            elif self.sw_from is not None:
                if self.pcur != self.sw_from:
                    a, b = self.sw_from, self.pcur
                    self.party[a], self.party[b] = self.party[b], self.party[a]
                self.sw_from = None
            else:
                held = self.party[self.pcur]["held"]
                self.sub_ids, self.sub_level, self.screen, self.cur = [0, 1, 3, 6], 1, "sub", 0

    def on_sub(self, k):
        n = len(self.sub_ids)
        if k in ("Down", "Up"):
            self.cur = max(0, min(n - 1, self.cur + (1 if k == "Down" else -1)))
        elif k == "B":
            if self.sub_level == 2:
                self.sub_ids, self.sub_level, self.cur = [0, 1, 3, 6], 1, 0
            else:
                self.screen = "party"
        elif k == "A":
            t = self._texts()[self.cur]
            held = self.party[self.pcur]["held"]
            if t == "SWITCH":
                self.screen, self.sw_from = "party", self.pcur
            elif t == "ITEM":
                self.sub_ids, self.sub_level, self.cur = ([4, 5, 6] if held else [4, 6]), 2, 0
            elif t == "GIVE":
                self.screen, self.gives, self.pocket, self.bcur = "bag", True, 1, 0
                self.sort_on_open()
            elif t == "TAKE":
                self.party[self.pcur]["held"] = 0
                self.screen, self.msg = "party", "Received the item."
            elif t == "CANCEL":
                self.on_sub("B")
            else:
                self.bad.append(t)

    def sort_on_open(self):
        """The game sorts the TM/HM and Berries pockets by id in RAM when the bag opens (item_menu.c
        UpdatePocketItemList); pocket 1 stands in for them."""
        self.bag.get(1, []).sort()

    def on_bag(self, k):
        n = len(self.bag.get(self.pocket, []))
        if self.pending is not None:
            if k == "A" and self.yn == 1:
                self.pending, self.msg = None, ""
            elif k == "A":
                self.party[self.pcur]["held"] = self.pending
                self.pending, self.msg, self.screen, self.gives = None, "", "party", False
            elif k == "B":
                self.pending, self.msg = None, ""
            return
        if k == "Right" or k == "Left":
            self.pocket = (self.pocket + (1 if k == "Right" else -1)) % 2
            self.bcur = 0
        elif k in ("Down", "Up"):
            self.bcur = max(0, min(n, self.bcur + (1 if k == "Down" else -1)))
        elif k == "B":
            self.screen = "sub" if self.gives else "start"
            if self.gives:
                self.gives, self.sub_ids, self.sub_level, self.cur = False, [4, 6], 2, 0
        elif k == "A":
            if not self.gives or self.bcur >= n:
                self.bad.append("bag A")
                return
            item = self.bag[self.pocket][self.bcur]
            held = self.party[self.pcur]["held"]
            if held:
                self.pending = item
                self.msg = self.swap_text(held, item)
            else:
                self.party[self.pcur]["held"] = item
                self.screen, self.gives, self.msg = "party", False, "Antidote was given to hold."

    @staticmethod
    def swap_text(held, item):
        return f"M0 is already holding one {ITEMS[held]['name']}. Would you like to switch the two items?"


def state(game, mode="overworld"):
    mons = [NS(personality=m["p"], held_item=m["held"], nickname=f"M{i}", species=255, level=5, hp=10, max_hp=10, status=0)
            for i, m in enumerate(game.party)]
    return GameState(frame=0, mode="overworld" if game.screen == "over" else "unknown", map_group=0, map_num=0,
                     x=0, y=0, party=mons)


def make_exec(game):
    ex = Executor(game, make_profile(), make_rom(), reader=lambda c, p: state(game))
    ex._items_cache = ITEMS
    ex._read_bag = lambda: {"Items": [{"id": i, "name": ITEMS[i]["name"], "qty": 1} for i in game.bag.get(0, [])],
                            "Poké Balls": [{"id": i, "name": ITEMS[i]["name"], "qty": 1} for i in game.bag.get(1, [])]}
    return ex


def a_presses(g):
    return [(s) for k, s in g.log if k == "A"]


# -- screen identification ------------------------------------------------------------------
def test_screen_identification_by_discriminators():
    g = Game()
    d = MenuDriver(g, make_profile(), make_rom())
    seen = [d.screen()]
    for key in ("Start", "Up", "Up", "Up", "A"):          # start menu, cursor to POKéMON (index 1), party
        g.press([NS(keys=(key,))])
        seen.append(d.screen())
    g.press([NS(keys=("A",))])                           # slot 1 submenu
    seen.append(d.screen())
    assert seen == ["overworld", "start_menu", "start_menu", "start_menu", "start_menu", "party_menu", "party_submenu"]


# -- party_order -----------------------------------------------------------------------------
def test_party_order_swaps_verifies_and_returns_to_overworld():
    g = Game(held=(0, 0, 0))
    ex = make_exec(g)
    r = ex.party_order(1, 3)
    assert r["status"] == "done" and r["reordered"] and r["from"] == 1 and r["to"] == 3
    assert [m["p"] for m in g.party] == [0x1002, 0x1001, 0x1000] and r["personalities"] == [0x1002, 0x1001, 0x1000]
    assert g.screen == "over" and g.bad == []
    assert a_presses(g) == ["start", "party", "sub", "party"]      # POKéMON, slot 1, SWITCH, slot 3: nothing else


def test_party_order_refuses_bad_slots_without_pressing():
    g = Game(held=(0, 0))
    ex = make_exec(g)
    for a, b, why in ((1, 1, "same_slot"), (0, 2, "bad_slot"), (1, 3, "bad_slot")):
        assert ex.party_order(a, b)["reason"] == why
    assert g.log == []


def test_dropped_press_retry_once():
    g = Game(held=(0, 0), drop=["Start"])
    assert make_exec(g).party_order(1, 2)["status"] == "done"
    assert [k for k, s in g.log].count("Start") == 2           # the retry
    g2 = Game(held=(0, 0), drop=["Start", "Start"])
    r = make_exec(g2).party_order(1, 2)
    assert r["status"] != "done" and r["reason"] == "menu_desync"
    assert [k for k, s in g2.log].count("Start") == 2           # once only, then stop
    assert g2.screen == "over"


def test_returns_to_overworld_after_a_mid_menu_failure():
    g = Game(held=(0, 0))
    # the submenu loses SWITCH: the entry is not found by text, nothing is pressed on a guess
    g.on_party_orig = g.on_party

    def party(k, g=g):
        g.on_party_orig(k)
        if g.screen == "sub":
            g.sub_ids = [0, 3, 6]
    g.on_party = party
    r = make_exec(g).party_order(1, 2)
    assert r["reason"] == "entry_not_found" and g.screen == "over" and g.bad == []
    assert a_presses(g) == ["start", "party"]


def test_unrecognised_submenu_reports_what_was_read_and_presses_nothing_on_it():
    """tides-04 e000994 (Rustboro Pokémon Center, item 95): the start cursor sat on BAG (grind's Exp. Share toggle),
    A on slot 1 opened a submenu that screen() read as party_menu; 7 presses: Start, Up, A, A, then B x3 (submenu,
    party, start menu), so a menu did open. The result must say what was read, and log it."""
    g = Game(held=(0, 0, 0))
    g.on_over = lambda k: setattr(g, "screen", "start") or setattr(g, "cur", 2) if k == "Start" else None
    g.on_party_orig = g.on_party

    def party(k, g=g):
        g.on_party_orig(k)
        if g.screen == "sub":
            g.sub_ids = [0, 1, 2, 3, 6, 5]          # a list the classifier does not take (CANCEL not last)
    g.on_party = party
    r = make_exec(g).party_order(1, 3)
    assert r["status"] == "interrupted" and r["reason"] == "menu_desync" and r["steps"] == 7
    assert [k for k, s in g.log] == ["Start", "Up", "A", "A", "B", "B", "B"] and g.screen == "over" and g.bad == []
    assert r["menu"]["screen"] == "party_menu"
    assert r["menu"]["entries"] == ["SUMMARY", "SWITCH", "FOLLOWER", "ITEM", "CANCEL", "TAKE"]
    assert "read party_menu" in r["hint"] and "TAKE" in r["hint"]


def field_move_rom(broken=None) -> RomImage:
    """A 33-entry submenu table (ids 0..32) followed by other data, as in the ROM at 0x0869ECF0 (audit r2 #1)."""
    rom, pos = bytearray(0x4000), STRINGS
    for i in range(33):
        raw = encode_text(SUB_TEXTS[-1] if i == 7 else f"E{i}")
        struct.pack_into("<II", rom, SUB_TBL + 8 * i, ROM_BASE + pos, ROM_BASE + 0x100 + 2 * i + 1)
        rom[pos:pos + len(raw)] = raw
        pos += len(raw) + 1
    struct.pack_into("<II", rom, SUB_TBL + 8 * 33, 0x70100, 0x7000F)
    if broken is not None:                  # a ROM-shaped text pointer past the end of the file
        struct.pack_into("<I", rom, SUB_TBL + 8 * broken, ROM_BASE + 0x100000)
    return RomImage.from_bytes(bytes(rom))


def test_field_move_entry_past_the_table_keeps_the_submenu_recognised():
    """Live ids [0,35,1,2,8,32,7]: 35 is MENU_FIELD_MOVES (33) + a field move, drawn from the move name, not the table."""
    g = Game(held=(0, 0, 0))
    for key in ("Start", "Up", "Up", "Up", "A", "A"):
        g.press([NS(keys=(key,))])
    g.sub_ids = [0, 35, 1, 2, 8, 32, 7]
    g.sync()
    d = MenuDriver(g, make_profile(), field_move_rom())
    assert d.table_len(ROM_BASE + SUB_TBL) == 33
    texts = d.entries("party_submenu")
    assert len(texts) == 7 and texts[1] == "<field move>" and texts[-1] == "CANCEL"
    assert d.screen() == "party_submenu"
    d2 = MenuDriver(g, make_profile(), field_move_rom(broken=5))
    g.sub_ids = [0, 5, 1, 2, 8, 32, 7]
    g.sync()
    with pytest.raises(MenuError) as e:
        d2.entries("party_submenu")
    assert e.value.reason == "menu_desync"


FIELD_MOVE_IDS = [15, 148, 249, 70, 57, 19, 291, 127, 100, 91, 290, 208, 135, 230]
FIELD_MOVE_NAMES = ["Cut", "Flash", "Rock Smash", "Strength", "Surf", "Fly", "Dive", "Waterfall", "Teleport", "Dig",
                    "Secret Power", "Milk Drink", "Soft-Boiled", "Sweet Scent"]
UNNAMED = "<field move>"


def field_move_info(ids=FIELD_MOVE_IDS) -> bytes:
    """gFieldMoveInfo entries (expansion 1.15.2, 12 bytes): two Thumb ROM pointers, the move id, a party message id."""
    return b"".join(struct.pack("<IIHH", ROM_BASE + 0x201 + 4 * i, ROM_BASE + 0x301 + 4 * i, m, i)
                    for i, m in enumerate(ids))


def info_rom(*blobs, at=0x3000) -> RomImage:
    """make_rom with each blob from ``at`` on, 0x200 apart."""
    data = bytearray(make_rom().bytes_at(ROM_BASE, 0x4000))
    for i, b in enumerate(blobs):
        data[at + 0x200 * i:at + 0x200 * i + len(b)] = b
    return RomImage.from_bytes(bytes(data))


def fake_tables(monkeypatch, layout=True):
    """RomTables with only the field moves (and Defog 432); ``layout`` False: an engine without field_move_info."""
    from pipeline.rom import tables
    names = {**dict(zip(FIELD_MOVE_IDS, FIELD_MOVE_NAMES)), 432: "Defog"}
    ids = {n: i for i, n in names.items()}
    L = {"field_move_info": {"size": 12, "is_unlocked_func": 4, "move": 8, "count": 14}} if layout else {}
    t = NS(_L=L, move=lambda m: NS(name=names[m]), move_id=ids.get)
    monkeypatch.setattr(tables, "RomTables", lambda rom, p: t)
    return t


def field_names(rom, n=16):
    d = MenuDriver(None, make_profile(), rom)
    return [d._field_move(k) for k in range(n)]


def test_field_moves_are_named_by_index_from_gfieldmoveinfo(monkeypatch):
    fake_tables(monkeypatch)
    assert field_names(info_rom(field_move_info())) == FIELD_MOVE_NAMES + [UNNAMED] * 2      # past the table: unnamed
    # a hack's own order is followed, and a move it appended is named too
    ids = FIELD_MOVE_IDS[:1] + FIELD_MOVE_IDS[:0:-1] + [432]
    assert field_names(info_rom(field_move_info(ids))) == ["Cut"] + FIELD_MOVE_NAMES[:0:-1] + ["Defog", UNNAMED]


def test_the_first_field_move_id_is_the_submenu_tables_length(monkeypatch):
    fake_tables(monkeypatch)
    g = Game()
    for key in ("Start", "Up", "Up", "Up", "A", "A"):
        g.press([NS(keys=(key,))])
    d = MenuDriver(g, make_profile(), info_rom(field_move_info()))
    first = d.table_len(ROM_BASE + SUB_TBL)
    assert first == len(SUB_TEXTS)
    g.sub_ids = [0, first, first + 5, first + 13, first + 14, 6]
    g.sync()
    assert d.entries("party_submenu") == ["SUMMARY", "Cut", "Fly", "Sweet Scent", UNNAMED, "CANCEL"]


LOOK_ALIKE = field_move_info([148])[:8] + struct.pack("<HH", 1, 0)


@pytest.mark.parametrize("blobs", [
    (LOOK_ALIKE + field_move_info(),),                                       # every index would be one off
    (field_move_info(), field_move_info()),                                  # which one the game uses is unknown
    (field_move_info(FIELD_MOVE_IDS[:-1]),),                                 # shorter than the layout's count
    (field_move_info()[:36] + bytes(12) + field_move_info()[48:],),          # a hole splits the table
    (field_move_info([148, 15] + FIELD_MOVE_IDS[2:]),),                      # Cut is not entry 0
    (field_move_info() + LOOK_ALIKE[:8] + struct.pack("<HH", 0xFFFF, 0),),   # an entry after it with no such move
    (),
], ids=["look_alike_before", "two_tables", "short", "hole", "cut_not_first", "bad_move_after", "none"])
def test_a_doubtful_gfieldmoveinfo_names_nothing(monkeypatch, blobs):
    fake_tables(monkeypatch)
    assert field_names(info_rom(*blobs)) == [UNNAMED] * 16


def test_the_old_field_move_list_is_read_as_before(monkeypatch):
    from pipeline.exec.menus import FIELD_MOVES
    fake_tables(monkeypatch, layout=False)
    assert field_names(info_rom(FIELD_MOVES)) == FIELD_MOVE_NAMES + [UNNAMED] * 2
    assert field_names(info_rom(FIELD_MOVES, FIELD_MOVES)) == [UNNAMED] * 16         # twice: not taken
    assert field_names(info_rom(FIELD_MOVES, at=0x3001)) == [UNNAMED] * 16           # not aligned: not that array
    assert field_names(info_rom(field_move_info())) == [UNNAMED] * 16                # no layout for the new table
    # the old list twice does not stop a 1.15.2 ROM's own table from being read
    fake_tables(monkeypatch)
    assert field_names(info_rom(FIELD_MOVES, FIELD_MOVES, field_move_info())) == FIELD_MOVE_NAMES + [UNNAMED] * 2


def test_field_moves_named_on_the_real_1_15_rom():
    from pathlib import Path

    from pipeline.rom.profile import load_profile
    path = Path(__file__).resolve().parents[1] / "roms/pokemon-hns-79ee6df0/rom/Pokémon Heart and Soul (v2.0.6).gba"
    if not path.exists():
        pytest.skip("H&S ROM not present")
    p, rom = load_profile("pokemon-hns-79ee6df0"), RomImage(path)
    d = MenuDriver(None, p, rom)
    assert [d._field_move(k) for k in range(16)] == FIELD_MOVE_NAMES + [UNNAMED] * 2
    # MENU_FIELD_MOVES as the game's own code has it: `subs r4, #34` beside its gFieldMoveInfo load
    first = d.table_len(p.layouts["FieldMenus"]["party_submenu_items_table"])
    assert first == 34 and rom.bytes_at(0x081A47D4, 2) == bytes((first, 0x3C))


def test_party_submenu_read_through_the_heap_pointer_in_a_center():
    """tides-04 item 95, measured live in the Rustboro Pokémon Center: sPartyMenuInternal read 0x0201DA9C (not the
    field's 0x0201D820); pointer+15 held the six ids on screen while the fixed address 0x0201D82F held [2, 0, 0, 0, 0, 3]."""
    g = Game(held=(0, 0, 0), heap=EW + 0x1DA9C)
    g.ew[SUB_LIST - EW:SUB_LIST - EW + 6] = bytes([2, 0, 0, 0, 0, 3])
    real_sync = g.sync

    def sync(g=g):
        real_sync()
        if g.heap + ACTIONS_OFF != SUB_LIST:
            g.ew[SUB_LIST - EW:SUB_LIST - EW + 6] = bytes([2, 0, 0, 0, 0, 3])     # stale: the heap moved
    g.sync = sync
    d = MenuDriver(g, make_profile(), make_rom())
    for key in ("Start", "Up", "Up", "Up", "A", "A"):
        g.press([NS(keys=(key,))])
    assert d.screen() == "party_submenu" and d.entries("party_submenu")[1] == "SWITCH"
    g2 = Game(held=(0, 0, 0), heap=EW + 0x1DA9C)
    real2 = g2.sync

    def sync2(g=g2):
        real2()
        g.ew[SUB_LIST - EW:SUB_LIST - EW + 6] = bytes([2, 0, 0, 0, 0, 3])
    g2.sync = sync2
    r = make_exec(g2).party_order(1, 3)
    assert r["status"] == "done" and [m["p"] for m in g2.party] == [0x1002, 0x1001, 0x1000]
    assert a_presses(g2) == ["start", "party", "sub", "party"]


def test_party_submenu_with_only_the_fixed_address_is_not_discovered():
    """An old profile (sPartySubmenuActions only, no pointer + offset) refuses with nothing pressed, never reads
    the fixed address (a heap field: garbage on another map)."""
    for drop in ("symbol", "layout"):
        g = Game(held=(0, 0))
        ex = make_exec(g)
        if drop == "symbol":
            del ex.profile.symbols["sPartyMenuInternal"]
        else:
            del ex.profile.layouts["PartyMenuInternal"]
        r = ex.party_order(1, 2)
        assert r["reason"] == "not_discovered" and g.log == [] and "PartyMenuInternal" in r["hint"]


def test_not_discovered_presses_nothing():
    g = Game(held=(0, 0))
    ex = make_exec(g)
    del ex.profile.symbols["gPartyMenuCursor"]
    r = ex.party_order(1, 2)
    assert r["reason"] == "not_discovered" and g.log == []


# -- take_item -------------------------------------------------------------------------------
def test_take_item_happy_and_event():
    g = Game(held=(1, 0))
    r = make_exec(g).take_item(1)
    assert r["status"] == "done" and r["item_event"] == {"type": "item_taken", "item": "Potion", "item_id": 1,
                                                          "slot": 1, "personality": 0x1000}
    assert g.party[0]["held"] == 0 and g.screen == "over" and g.bad == []
    assert a_presses(g) == ["start", "party", "sub", "sub"]        # POKéMON, slot 1, ITEM, TAKE


def test_take_item_nothing_held_presses_nothing():
    g = Game(held=(0, 0))
    r = make_exec(g).take_item(1)
    assert r["reason"] == "holding_nothing" and g.log == []


# -- give_item -------------------------------------------------------------------------------
def test_give_item_happy_and_event():
    g = Game(held=(0, 0))
    r = make_exec(g).give_item(2, "poké ball")
    assert r["status"] == "done" and r["item_event"]["type"] == "item_given" and r["item_event"]["item"] == "Poké Ball"
    assert r["item_event"]["slot"] == 2 and g.party[1]["held"] == 3 and g.screen == "over" and g.bad == []


def test_give_item_swap_prompt_answered_only_when_it_names_the_held_item():
    g = Game(held=(1, 0))                       # holding a Potion; give the Antidote (pocket 0, index 1)
    r = make_exec(g).give_item(1, "Antidote")
    assert r["status"] == "done" and g.party[0]["held"] == 2 and r["item_event"]["replaced"] == "Potion"
    g2 = Game(held=(1, 0))
    g2.swap_text = lambda held, item: "Do you want to swap?"           # names no item
    r2 = make_exec(g2).give_item(1, "Antidote")
    assert r2["status"] == "interrupted" and r2["reason"] == "unexpected_prompt"
    assert g2.party[0]["held"] == 1 and g2.screen == "over"
    assert [k for k, s in g2.log if s == "bag"].count("A") == 1        # only the item selection, no Yes


def test_give_item_swap_answers_yes_once_and_only_with_the_cursor_on_yes():
    g = Game(held=(1, 0))
    make_exec(g).give_item(1, "Antidote")
    assert [k for k, s in g.log if s == "bag"].count("A") == 2        # the item, then YES once
    g2 = Game(held=(1, 0))
    g2.yn = 1                                                         # the cursor is on NO
    r = make_exec(g2).give_item(1, "Antidote")
    assert r["status"] == "interrupted" and r["reason"] == "unexpected_prompt" and "not on YES" in r["hint"]
    assert g2.party[0]["held"] == 1 and g2.screen == "over"
    assert [k for k, s in g2.log if s == "bag"].count("A") == 1        # no A on NO


def test_bridge_timeout_mid_goal_backs_out_and_says_what_state_the_game_may_be_in():
    from pipeline.emu.client import BridgeTimeout
    g = Game(held=(0, 0))
    ex = make_exec(g)
    orig, fired = g.press, []

    def press(seq):
        if g.screen == "sub" and not fired:
            fired.append(1)
            raise BridgeTimeout("bridge did not answer within 10s")
        return orig(seq)
    g.press = press
    g.ping = lambda: {"frame": 0}
    r = ex.party_order(1, 2)
    assert r["status"] == "interrupted" and r["reason"] == "bridge_error"
    assert "backed out" in r["hint"] and g.screen == "over"
    g2 = Game(held=(0, 0))
    ex2 = make_exec(g2)

    def dead(*a):
        raise BridgeTimeout("down")
    g2.press = lambda seq: dead() if g2.screen == "sub" else Game.press(g2, seq)
    g2.ping = dead
    r2 = ex2.party_order(1, 2)
    assert r2["reason"] == "bridge_error" and "still does not answer" in r2["hint"] and g2.screen == "sub"


def test_give_item_reads_the_row_after_the_bag_sorts_the_pocket():
    berries = {4: {"id": 4, "name": "Pecha Berry", "pocket": "Poké Balls"}, 5: {"id": 5, "name": "Oran Berry", "pocket": "Poké Balls"}}
    g = Game(held=(0, 0), bag={0: [], 1: [5, 4]})           # RAM order [Oran, Pecha]; GIVE opens it sorted [Pecha, Oran]
    ex = make_exec(g)
    ex._items_cache = {**ITEMS, **berries}
    ex._read_bag = lambda: {"Items": [], "Poké Balls": [{"id": i, "name": berries[i]["name"], "qty": 1} for i in g.bag[1]]}
    r = ex.give_item(1, "Oran Berry")
    assert r["status"] == "done" and g.party[0]["held"] == 5 and g.bad == []


def test_give_item_refuses_when_the_row_under_the_cursor_is_not_the_item():
    """bag_to_item re-reads the pocket after moving the cursor: a pocket that changed under it (here the rows swap
    once the cursor leaves row 0) is menu_desync, and no A is pressed in the bag."""
    g = Game(held=(0, 0))                                   # Items pocket [Potion, Antidote]; give the Antidote
    ex = make_exec(g)
    ex._read_bag = lambda: {"Items": [{"id": i, "name": ITEMS[i]["name"], "qty": 1}
                                      for i in (g.bag[0] if g.bcur == 0 else g.bag[0][::-1])], "Poké Balls": []}
    r = ex.give_item(1, "Antidote")
    assert r["status"] == "interrupted" and r["reason"] == "menu_desync" and "not item 2" in r["hint"]
    assert g.party[0]["held"] == 0 and g.screen == "over" and g.bad == []
    assert [k for k, s in g.log if s == "bag"].count("A") == 0


def test_give_item_refusals_press_nothing():
    g = Game(held=(0, 0), bag={0: [1], 1: []})
    ex = make_exec(g)
    assert ex.give_item(1, "Antidote")["reason"] == "not_in_bag"
    assert ex.give_item(1, "Mystery")["reason"] == "unknown_item"
    assert ex.give_item(5, "Potion")["reason"] == "bad_slot"
    assert g.log == []


def test_give_item_precheck_uses_holdable_before_any_press():
    g = Game(held=(0, 0))
    ex = make_exec(g)
    ex._items_cache = {**ITEMS, 9: {"id": 9, "name": "Escape Rope Key", "pocket": "Key Items", "importance": 1},
                       10: {"id": 10, "name": "Orange Mail", "pocket": "Items", "importance": 0},
                       1: {**ITEMS[1], "importance": 0}}
    assert ex.give_item(1, "Escape Rope Key")["reason"] == "not_holdable"
    m = ex.give_item(1, "Orange Mail")
    assert m["reason"] == "mail_unsupported" and "5c-3b" in m["hint"]
    assert g.log == []
    assert ex.give_item(1, "Potion")["status"] == "done"


def test_holdable_info_values():
    from pipeline.nuzlocke.lookups import holdable_info
    assert holdable_info({"name": "Potion", "pocket": "Items", "importance": 0})[0] is True
    assert holdable_info({"name": "Poké Ball", "pocket": "Poké Balls", "importance": 0})[0] is True
    assert holdable_info({"name": "HM01", "pocket": "TM/HM", "importance": 1})[0] is False
    assert holdable_info({"name": "Bike", "pocket": "Key Items", "importance": 1})[0] is False
    assert holdable_info({"name": "Exp. Share", "pocket": "Key Items", "importance": 0})[0] == "unverified"
    assert holdable_info({"name": "Wave Mail", "pocket": "Items", "importance": 0})[0] is False


def test_item_menu_entries_are_cached_and_re_verified_cheaply():
    """context_entries scans 256 KB of EWRAM once for the bag's {list pointer, buffer, count} fields; the next open
    re-reads only those 9 bytes, so another item's list in that buffer is read without a scan."""
    rom, pos = bytearray(0x4000), 0x1000
    for i, t in enumerate(("USE", "TOSS", "GIVE", "CANCEL")):
        raw = encode_text(t)
        rom[pos - 1] = 0xFF
        rom[pos:pos + len(raw)] = raw
        struct.pack_into("<II", rom, 0x2000 + 8 * i, ROM_BASE + pos, ROM_BASE + 0x101)
        pos += len(raw) + 4
    struct.pack_into("<I", rom, 0x3000, ROM_BASE + 0x2000)          # the code's literal for the table
    g = Game()
    g.screen = "bag"
    g.sync()
    buf = EW + 0x5000
    struct.pack_into("<I", g.ew, buf - 4 - EW, buf)                # contextMenuItemsPtr -> its own buffer
    g.ew[buf - EW:buf - EW + 5] = bytes((0, 2, 1, 3, 4))           # USE GIVE TOSS CANCEL, then its count
    g.ew[GWIN - EW + 12 * 3] = 0
    g.ew[SMENU - EW + 2:SMENU - EW + 6] = bytes((0, 0, 3, 3))
    scans = []
    orig = g.read_many
    g.read_many = lambda rs: (scans.append(1) if len(rs) > 4 else None, orig(rs))[1]
    d = MenuDriver(g, make_profile(), RomImage.from_bytes(bytes(rom)))
    assert d.context_entries() == ["USE", "GIVE", "TOSS", "CANCEL"] and len(scans) == 1
    assert d.context_entries() == ["USE", "GIVE", "TOSS", "CANCEL"] and len(scans) == 1
    g.ew[buf - EW:buf - EW + 4] = bytes((2, 0, 1, 3))
    assert d.context_entries() == ["GIVE", "USE", "TOSS", "CANCEL"] and len(scans) == 1
    g.ew[buf - EW + 4] = 2                                         # the fields no longer hold a 4-entry list: scan
    with pytest.raises(MenuError):
        d.context_entries()
    assert len(scans) == 2


def test_bag_to_reaches_an_item_late_in_a_full_pocket():
    g = Game(bag={0: [1] * 80, 1: [3]})                 # the Seaglass Items pocket holds 80 slots
    g.screen = "bag"
    g.sync()
    MenuDriver(g, make_profile(), make_rom()).bag_to(0, 70, "find item 70")
    assert g.bcur == 70


# -- a field multichoice is not the start menu (8e107c2e) -------------------------------------
def on_field_list(n, profile=None, ids=None):
    """The field locked with an n-entry list open over the stale sStartMenuActions (POKéDEX, POKéMON, BAG, DEXNAV, '',
    SAVE, OPTION unless `ids`): n=7 is the real start menu, fewer is a multichoice or yes/no reading the first n ids."""
    g = Game()
    g.screen = "start"
    g.sync()
    g.ew[SMENU - EW + 4] = n - 1
    if ids is not None:
        g.ew[START_LIST - EW:START_LIST - EW + len(ids)] = bytes(ids)
    return g, MenuDriver(g, profile or make_profile(), make_rom())


@pytest.mark.parametrize("n, ids, stale", [
    (3, None, ["POKéDEX", "POKéMON", "BAG"]),                     # a 3-entry multichoice
    (2, [1, 2, 7, 4, 5, 6, 0], ["POKéMON", "BAG"]),              # a yes/no over a list starting POKéMON, BAG
])
def test_a_short_list_over_the_stale_start_list_is_dialogue(n, ids, stale):
    d = on_field_list(n, ids=ids)[1]
    assert d.entries("start", n) == stale       # the stale ids decode as start entries: only the last one tells
    assert d.screen() == "dialogue"


def test_the_full_start_menu_ending_in_option_is_the_start_menu():
    assert on_field_list(7)[1].screen() == "start_menu"


@pytest.mark.parametrize("n", [7, 3, 2])
def test_no_start_menu_entries_in_the_profile_never_says_start_menu(n):
    p = make_profile()
    del p.layouts["FieldMenus"]["start_menu_entries"]
    assert on_field_list(n, p)[1].screen() == "dialogue"


def test_mark_start_menu_leaves_a_multichoice_prompt_as_dialogue():
    from pipeline.exec.menus import mark_start_menu
    st = GameState(frame=1, mode="dialogue", map_group=0, map_num=1, x=2, y=3, party=[], text="Which one?",
                   prompt_open=True, cursor=0)
    assert mark_start_menu(st, NS(menus=on_field_list(3)[1])).screen is None
    out = st.summary()
    assert out["mode"] == "dialogue" and out["prompt_open"] is True and "menu" not in out   # choose/answer_prompt see a prompt
    assert mark_start_menu(st, NS(menus=on_field_list(7)[1])).screen == "start_menu"     # the same read on the real menu


@pytest.mark.parametrize("n", [7, 8])
def test_a_script_list_as_long_as_the_start_menu_is_a_list_choose_works_on(n):
    """The start menu's ids stay in RAM, so a list of its length reads as it: the window's height tells them apart
    (2 tiles an entry for a script's list, 2 more for the start menu)."""
    ids, p = [0, 1, 2, 7, 4, 5, 3][:n - 1] + [6], make_profile()
    p.symbols["sStartMenuActions"] = sym(START_LIST, n)
    g, d = on_field_list(n, p, ids)
    height, at = GWIN - EW + 12 * 1 + 4, SMENU - EW + 2
    g.ew[height] = 2 * n + 2
    assert d.entries("start", n)[-1] == "OPTION" and d.screen() == "start_menu"
    g.ew[height] = 2 * n
    assert d.screen() == "dialogue"
    keys, open_ = [], [True]

    def press(seq):
        keys.append(seq[0].keys[0])
        g.ew[at] += {"Down": 1, "Up": -1}.get(keys[-1], 0)
        open_[0] = keys[-1] != "A"
    g.press = press
    ex = Executor(g, p, make_rom(), reader=lambda c, _: GameState(
        frame=1, mode="dialogue" if open_[0] else "overworld", map_group=0, map_num=1, x=2, y=3, prompt_open=open_[0],
        cursor=g.ew[at]))
    ex._menus_cache = d
    read = ex._read

    def with_choices(c, prof):
        st = read(c, prof)
        st.choices = n
        return st
    ex._read = with_choices
    out = ex.advance_dialog()
    assert out["reason"] == "choice_prompt" and keys == [], out         # not menu_open, and nothing pressed
    view = ex._state().summary()
    assert view["mode"] == "dialogue" and f"{n} options" in view["note"] and "cannot be read" in view["note"]
    assert "press_buttons" not in str(out) + str(view) and "B" not in view["note"].split()
    assert ex.choose(4)["status"] == "done" and keys == ["Down"] * 4 + ["A"]


@pytest.mark.parametrize("n", [5, 6])
def test_bag_pos_reads_the_scroll_after_the_engines_pocket_count(n):
    """struct BagPosition: cursorPosition[n] at +8, then scrollPosition[n]; its size gives n."""
    g, prof = Game(), make_profile()
    prof.symbols["gBagPosition"] = sym(BAGPOS, 8 + 4 * n)
    g.ew[BAGPOS - EW + 5] = n - 1
    struct.pack_into(f"<{2 * n}H", g.ew, BAGPOS - EW + 8, *range(1, n + 1), *range(100, 100 * n + 1, 100))
    d = MenuDriver(g, prof, make_rom())
    assert [d.bag_pos(k) for k in range(n)] == [(n - 1, 101 * (k + 1), n) for k in range(n)]


# -- give_item to a holder: the question is on a second page, after a key ---------------------------------------------
class PagedGame(Game):
    """"X is already holding one Potion." waits for a key; the YES/NO comes with the next page, `slow` frames later. YES
    puts the held item in the bag and takes the new one. `stuck`: no key turns the page; `other`: another question."""
    page, slow, stuck, other = None, 0, False, None

    def __init__(self, held=1, **kw):
        super().__init__(held=(held, 0), bag={0: [2], 1: [3]})
        self.__dict__.update(kw)

    def advance(self, n):
        if self.page and self.page[0] == "print":
            left = self.page[1] - n
            self.page = ("print", left) if left > 0 else None
            if left <= 0:
                self.pending = self.new
            self.sync()
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        if self.page:
            self.log.append((k, self.page[0]))
            if self.page[0] == "key" and not self.stuck and k in ("A", "B"):
                self.page, self.msg = ("print", self.slow), self.other or self.msg
        elif self.pending is not None:
            self.log.append((k, "question"))
            if k == "A" and self.yn == 0 and not self.other:
                old, self.party[self.pcur]["held"] = self.party[self.pcur]["held"], self.new
                self.bag[0][self.bag[0].index(self.new)] = old
            elif k == "A":
                self.bad.append("another question answered")
            self.pending, self.msg = None, ""
        else:
            super().press(seq)
            if self.pending is not None:
                self.new, self.pending, self.page, self.screen, self.gives = self.pending, None, ("key", 0), "party", False
        self.sync()
        return 0


@pytest.mark.parametrize("held, pressed", [(1, ["bag", "key", "question"]), (0, ["bag"])])
def test_give_item_presses_one_a_per_page(held, pressed):
    g = PagedGame(held)
    r = make_exec(g).give_item(1, "Antidote")
    assert r["status"] == "done" and r["item_event"].get("replaced") == ("Potion" if held else None), r
    assert (g.party[0]["held"], g.party[1]["held"], g.screen, g.bad) == (2, 0, "over", [])
    assert not held or g.bag[0] == [1]
    a = a_presses(g)
    assert a[a.index("bag"):] == pressed


@pytest.mark.parametrize("kw, reason", [
    ({"slow": 400}, None), ({"yn": 1}, "unexpected_prompt"), ({"yn": 1, "slow": 400}, "unexpected_prompt"),
    ({"other": "Would you like to use the Antidote now?"}, "unexpected_prompt"), ({"stuck": True}, "menu_desync")])
def test_give_item_to_a_holder_answers_only_the_swap_question(kw, reason):
    g = PagedGame(**kw)
    r = make_exec(g).give_item(1, "Antidote")
    assert g.bad == [] and a_presses(g).count("question") == (0 if reason else 1)
    assert (g.party[0]["held"], g.bag[0]) == ((1, [2]) if reason else (2, [1]))
    if reason:
        assert (r["status"], r["reason"]) == ("interrupted", reason) and "potion" in r["hint"].lower()
    else:
        assert r["status"] == "done" and g.screen == "over"


def test_give_item_already_held_presses_nothing():
    g = PagedGame(held=2)
    assert make_exec(g).give_item(1, "Antidote")["reason"] == "already_holding" and g.log == []
