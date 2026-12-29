"""nickname against a simulated naming keyboard (wrapping cursor, a shorter button column, clamped page switches),
the cursor planner on the explored graph, and the nickname rules."""
import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.naming import char_cells, plan_char
from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import EWRAM, IWRAM
from pipeline.rom.discover.naming_screen import bfs, decode_graph, encode_graph, explore, find_keyboard_pages, grid_at
from pipeline.rom.profile import Profile, Symbol
from pipeline.state.pokemon import decode_party_mon
from pipeline.state.reader import GameState
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.helpers.mon_builder import build_party_mon
from tests.test_nuzlocke_engine import env, make_engine, mon, st  # noqa: F401 - env is a fixture

EW, IW = EWRAM[0], IWRAM[0]
GMAIN, PTRVAR, STRUCT, CURSOR = IW + 0x14B4, EW + 0xB0E8, EW + 0x2D6F0, EW + 0x3983E
BUF, PAGE, TMPL = 0x1800, 0x1E22, 0x1E28
CB_OVER, CB_NAMING = 0x08179791, 0x08176881
GRIDS = {"lower": ["abcdef .", "ghijkl ,", "mnopqrs ", "tuvwxyz "],
         "upper": ["ABCDEF .", "GHIJKL ,", "MNOPQRS ", "TUVWXYZ "],
         "symbols": ["01234   ", "56789   ", "!?♂♀/-  ", "…“”‘’   "]}
PAGE_VAL = {"upper": 1, "lower": 2, "symbols": 0}
VAL_PAGE = {v: k for k, v in PAGE_VAL.items()}
WIDTH = {"upper": [8, 8, 8, 8], "lower": [8, 8, 8, 8], "symbols": [5, 5, 6, 5]}
BTN_IN, BTN_OUT = {0: 0, 1: 0, 2: 1, 3: 2}, {0: 0, 1: 2, 2: 3}
KB_TBL = 0x2000


def make_rom(max_chars=12, icon=3):
    rom = bytearray(0x4000)
    for p, off in (("lower", 0), ("upper", 0x20), ("symbols", 0x40)):
        for y, row in enumerate(GRIDS[p]):
            for x, ch in enumerate(row):
                rom[KB_TBL + off + y * 8 + x] = 0 if ch == " " else encode_text(ch)[0]
    rom[0x300:0x306] = bytes((0, max_chars, icon, 1, 1, 0x23))      # iconFunction 1 player, 2 box, 3 Pokémon
    struct.pack_into("<I", rom, 0x308, ROM_BASE + 0x400)            # the template's title text
    rom[0x400:0x40B] = encode_text("YOUR NAME?")
    return RomImage.from_bytes(bytes(rom))


def sym(a, n=4):
    return Symbol(a, n, ["t"])


class Keyboard:
    """cursor (x, y) with x = 8 the button column; keys Left/Right/Up/Down (wrapping), Select, Start, A, B."""

    def __init__(self, max_chars=12, glitch=(), drop=(), party=()):
        self.ew, self.iw = bytearray(0x40000), bytearray(0x8000)
        self.page, self.x, self.y, self.buf, self.max = "upper", 0, 0, "", max_chars
        self.open, self.log, self.bad, self.final = True, [], [], None
        self.glitch, self.drop = list(glitch), list(drop)         # A-press numbers that type a wrong letter / keys dropped once
        self.party, self.a_count = list(party), 0
        self.pc_message = self.pc_wait = False    # pc_message: OK shows "sent to the PC" inside the keyboard, A closes it
        # the struct is a live heap block: a MemBlock header {allocated, magic 0xA3A3, size, prev, next} right before it
        struct.pack_into("<HHIII", self.ew, STRUCT - EW - 16, 1, 0xA3A3, 0x2000, STRUCT - 16, STRUCT - 16)
        self.sync()

    def sync(self):
        struct.pack_into("<II", self.iw, GMAIN - IW, 0, CB_NAMING if self.open else CB_OVER)
        struct.pack_into("<I", self.ew, PTRVAR - EW, STRUCT)
        b = self.buf.encode("latin-1", "replace")
        self.ew[STRUCT - EW + BUF:STRUCT - EW + BUF + 16] = (bytes(encode_text(self.buf)[:-1]) + b"\xff" * 16)[:16]
        self.ew[STRUCT - EW + PAGE] = PAGE_VAL[self.page]
        struct.pack_into("<I", self.ew, STRUCT - EW + TMPL, ROM_BASE + 0x300)
        struct.pack_into("<HH", self.ew, CURSOR - EW, self.x, self.y)

    def advance(self, n):
        return 0

    def read(self, a, n):
        mem, base = (self.ew, EW) if a < IW else (self.iw, IW)
        return bytes(mem[a - base:a - base + n])

    def read_many(self, rs):
        return [self.read(a, n) for a, n in rs]

    def press(self, seq):
        k = seq[0].keys[0]
        self.log.append((k, self.page, self.x, self.y))
        if k in self.drop:
            self.drop.remove(k)
            return 0
        getattr(self, "key_" + k)()
        self.sync()
        return 0

    def _col(self):
        return 3 if self.x == 8 else 4

    def key_Right(self):
        old = self.x
        self.x = (self.x + 1) % 9
        self._remap(old)

    def key_Left(self):
        old = self.x
        self.x = (self.x - 1) % 9
        self._remap(old)

    def _remap(self, old):
        if self.x == 8:
            self.y = BTN_IN[self.y]
        elif old == 8:
            self.y = BTN_OUT[self.y]

    def key_Down(self):
        self.y = (self.y + 1) % self._col()

    def key_Up(self):
        self.y = (self.y - 1) % self._col()

    def key_Select(self):
        self.page = {"upper": "lower", "lower": "symbols", "symbols": "upper"}[self.page]
        if self.x < 8:
            self.x = min(self.x, WIDTH[self.page][self.y] - 1)

    def key_Start(self):
        self.x, self.y = 8, 2

    def key_A(self):
        self.a_count += 1
        if self.pc_wait:
            self.open = self.pc_wait = False
            return
        if self.x == 8:
            if self.y == 2:
                self.open, self.final, self.pc_wait = self.pc_message, self.buf, self.pc_message
            else:
                self.bad.append(f"A on button {self.y}")
            return
        ch = GRIDS[self.page][self.y][self.x]
        if self.a_count in self.glitch:
            ch = "Q"
        if len(self.buf) >= self.max:            # a blank cell types a space, as on the game's keyboard
            return
        self.buf += ch
        if len(self.buf) == self.max:
            self.x, self.y = 8, 2

    def key_B(self):
        if not self.buf:
            self.bad.append("B on empty")
            return
        self.buf = self.buf[:-1]


def make_profile(kb_graph, layout="expansion"):
    lay = {"grids": GRIDS, "grid_addr": {}, "moves": encode_graph(kb_graph), "pages": PAGE_VAL, "buffer_off": BUF,
           "page_off": PAGE, "template_off": TMPL, "aliases": [PTRVAR], "start_cell": "1:8,2", "cols": 8, "rows": 4}
    return Profile(rom_id="t", sha1="", base="x", layout=layout,
                   symbols={"gMain": sym(GMAIN, 1084), "sNamingScreen": sym(PTRVAR), "sNamingCursor": sym(CURSOR)},
                   mode_signatures={"overworld": CB_OVER, "naming_screen": CB_NAMING}, layouts={"NamingScreen": lay})


_GRAPH = None


def explored():
    global _GRAPH
    if _GRAPH is None:
        k = Keyboard()
        _GRAPH = explore(lambda: (PAGE_VAL[k.page], k.x, k.y), lambda key: k.press([NS(keys=(key,))]))
    return _GRAPH


def make_exec(kb, max_chars=12, party=(), layout="expansion", read_back=False, icon=3, player=""):
    def names():   # read_back: the confirmed name comes back through the real struct decoder
        if not (read_back and kb.final):
            return list(party)
        return [*party, decode_party_mon(build_party_mon(layout=layout, nickname=kb.final), layout).nickname]

    ex = Executor(kb, make_profile(explored(), layout), make_rom(max_chars, icon), reader=lambda c, p: GameState(
        frame=0, mode="dialogue", map_group=0, map_num=0, x=0, y=0, player_name=player or kb.final or "", party=[
            NS(personality=i + 1, nickname=n, species=1, level=5, hp=10, max_hp=10, status=0) for i, n in enumerate(names())]))
    ex._read_pc = lambda: {"boxes": []}
    return ex


# -- the graph and the planner (no emulator) ---------------------------------------------------------------
def test_exploration_finds_every_cell_of_every_page_and_the_switches():
    g = explored()
    pages = {s[0] for s in g}
    assert pages == {0, 1, 2}
    assert (1, 8, 2) in g and (1, 0, 3) in g and (2, 7, 3) in g
    assert g[(1, 0, 0)]["Left"] == (1, 8, 0) and g[(1, 0, 0)]["Up"] == (1, 0, 3)            # it wraps
    assert g[(1, 7, 2)]["Right"] == (1, 8, 1)                                                # into the shorter column
    assert g[(1, 7, 2)]["Select"] == (2, 7, 2) and g[(2, 7, 2)]["Select"] == (0, 5, 2)       # a clamped landing
    assert decode_graph(encode_graph(g)) == g


def test_planner_takes_the_shortest_path_and_uses_the_wrap():
    g = explored()
    assert bfs(g, (1, 0, 0), (1, 1, 0)) == ["Right"]
    assert bfs(g, (1, 0, 0), (1, 7, 0)) == ["Left", "Left"]                  # wraps through the button column
    assert bfs(g, (1, 0, 0), (1, 0, 3)) == ["Up"]
    assert bfs(g, (1, 0, 0), (1, 3, 3)) == ["Up", "Right", "Right", "Right"] or len(bfs(g, (1, 0, 0), (1, 3, 3))) == 4
    assert bfs(g, (1, 0, 0), (1, 0, 0)) == []


def test_planner_switches_page_for_a_lowercase_letter():
    g = explored()
    cells = char_cells({"grids": GRIDS})
    target, keys = plan_char(g, PAGE_VAL, cells, "a", (1, 0, 0))
    assert target == (2, 0, 0) and keys == ["Select"]
    target, keys = plan_char(g, PAGE_VAL, cells, "7", (1, 0, 0))                # symbols: two switches
    assert target[0] == 0 and keys.count("Select") == 2 and len(keys) <= 6
    assert plan_char(g, PAGE_VAL, cells, "@", (1, 0, 0)) is None


def test_keyboard_grids_are_decoded_from_rom_tables():
    rom = make_rom()
    data = rom.bytes_at(ROM_BASE, len(rom))
    pages = find_keyboard_pages(data)
    assert set(pages) == {"lower", "upper", "symbols"}
    assert ["".join(r) for r in grid_at(data, pages["upper"])] == GRIDS["upper"]
    assert ["".join(r) for r in grid_at(data, pages["symbols"])][2] == "!?♂♀/-  "


# -- nickname --------------------------------------------------------------------------------------------------
def test_nickname_types_across_pages_and_confirms_with_a_checked_buffer():
    kb = Keyboard()
    r = make_exec(kb, party=["Hotwings"]).nickname("Pebble7")
    assert r["status"] == "done" and kb.final == "Pebble7" and not kb.open and kb.bad == []
    a_cells = [(p, x, y) for k, p, x, y in kb.log if k == "A"]
    assert len(a_cells) == 8                                                  # 7 letters and OK
    assert all(x < 8 for p, x, y in a_cells[:-1]) and a_cells[-1][1] == 8


def test_wrong_letter_corrected():
    kb = Keyboard(glitch=[3])                                                  # the 3rd A types a Q instead of the letter
    r = make_exec(kb).nickname("Rocky")
    assert r["status"] == "done" and kb.final == "Rocky" and kb.bad == []
    assert [k for k, *_ in kb.log].count("B") == 1                            # backspaced once, never on an empty buffer


def test_a_dropped_move_is_replanned_from_the_actual_cell():
    kb = Keyboard(drop=["Right", "Down"])
    r = make_exec(kb).nickname("Gnome")
    assert r["status"] == "done" and kb.final == "Gnome" and kb.bad == []


def test_a_dropped_a_press_is_pressed_again():
    kb = Keyboard(drop=["A"])
    assert make_exec(kb).nickname("Ab")["status"] == "done" and kb.final == "Ab"


class LateKeyboard(Keyboard):
    """A cursor key moves the cursor ``late`` frames after it goes down; keys pressed meanwhile wait their turn."""

    def __init__(self, late):
        self.late, self.now, self.queue = late, 0, []
        super().__init__()

    def advance(self, n):
        for _ in range(n):
            self.now += 1
            while self.queue and self.queue[0][0] <= self.now:
                getattr(self, "key_" + self.queue.pop(0)[1])()
                self.sync()
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        self.log.append((k, self.page, self.x, self.y))
        self.queue.append((self.now + (self.late if k in ("Up", "Down", "Left", "Right") else 1), k))
        return self.advance(seq[0].hold + seq[0].release)


@pytest.mark.parametrize("late", [1, 30, 52, 60, 100])
def test_a_cursor_that_moves_late_never_confirms_a_wrong_name(late):
    kb = LateKeyboard(late)
    r = make_exec(kb).nickname("Ab-c")
    kb.advance(300)
    if late < 54:                                                   # 24 frames of press and at least 30 of waiting
        assert r["status"] == "done" and kb.final == "Ab-c" and kb.bad == [], r
        assert len(kb.log) == 20                                    # no key pressed twice, no letter taken back
    else:
        assert r["status"] != "done" and kb.final is None and kb.open, r


def test_a_blank_cell_types_a_space():
    assert char_cells({"grids": {"upper": ["AB C"]}})[" "] == [("upper", 2, 0)]
    kb = Keyboard()
    r = make_exec(kb, read_back=True).nickname("Beacon Fire")
    assert r["status"] == "done" and r["reason"] == "named" and kb.final == "Beacon Fire" and kb.bad == []


def test_unsupported_character_refused_before_pressing():
    kb = Keyboard()
    r = make_exec(kb).nickname("Pe@ble")
    assert r["status"] == "failed" and r["reason"] == "unsupported_character" and kb.log == [] and "keyboard" in r


def test_duplicate_refused_before_pressing():
    kb = Keyboard()
    r = make_exec(kb, party=["Pebble"]).nickname("pebble")
    assert r["reason"] == "name_taken" and kb.log == []


def test_max_length_is_the_screens_capped_by_what_the_layout_stores():
    kb = Keyboard(max_chars=5)
    assert make_exec(kb, max_chars=5).nickname("Abcdef")["reason"] == "too_long" and kb.log == []
    kb = Keyboard(max_chars=12)
    r = make_exec(kb).nickname("Abcdefghijklm")                                # 13 > the screen's 12
    assert r["reason"] == "too_long" and "12" in r["hint"] and kb.log == []
    kb = Keyboard(max_chars=12)
    r = make_exec(kb, layout="vanilla").nickname("Abcdefghijk")                # a vanilla Pokemon stores 10
    assert r["reason"] == "too_long" and "10" in r["hint"] and kb.log == []
    kb = Keyboard(max_chars=12)
    assert make_exec(kb).nickname("Abcdefghij")["status"] == "done" and kb.final == "Abcdefghij"


@pytest.mark.parametrize("name", ["Firecracker", "Firecrackers"])
def test_an_eleven_or_twelve_character_name_on_expansion_is_typed_and_verified(name):
    kb = Keyboard(max_chars=12)
    r = make_exec(kb, read_back=True).nickname(name)
    assert r["status"] == "done" and r["reason"] == "named" and kb.final == name and r["nickname_event"]["name"] == name


def test_not_on_the_keyboard_presses_nothing():
    kb = Keyboard()
    kb.open = False
    kb.sync()
    r = make_exec(kb).nickname("Pebble")
    assert r["reason"] == "not_on_keyboard" and kb.log == []


def test_not_discovered_presses_nothing():
    kb = Keyboard()
    ex = make_exec(kb)
    del ex.profile.layouts["NamingScreen"]["grids"]
    r = ex.nickname("Pebble")
    assert r["reason"] == "not_discovered" and "naming_screen" in r["hint"] and kb.log == []


def test_the_player_name_keyboard_is_checked_against_the_player_name_not_the_party():
    kb = Keyboard(max_chars=7)
    r = make_exec(kb, max_chars=7, icon=1, party=["Marin"]).nickname("Marin")    # a Pokémon's name is no bar here
    assert r["status"] == "done" and r["reason"] == "named" and r["what"] == "player" and kb.final == "Marin"
    assert "nickname_event" not in r
    kb = Keyboard(max_chars=7)
    r = make_exec(kb, max_chars=7, icon=1, player="WALKER").nickname("Marin")
    assert r["reason"] == "named_unverified" and r["what"] == "player" and "WALKER" in r["hint"]


def test_a_keyboard_of_unknown_kind_says_it_may_be_the_player_or_a_box():
    kb = Keyboard()
    r = make_exec(kb, icon=0).nickname("Marin")
    assert r["reason"] == "named_unverified" and "player's or a box's" in r["hint"] and "nickname_event" not in r


def test_a_pokemon_name_says_what_it_named():
    kb = Keyboard()
    r = make_exec(kb, read_back=True).nickname("Pebble")
    assert r["reason"] == "named" and r["what"] == "pokemon"


def test_a_named_result_waits_for_the_field_to_unlock():
    kb = Keyboard()
    ex, closed = make_exec(kb, read_back=True), []
    read, advance = ex._state, kb.advance

    def state():
        s = read()
        s.mode = "dialogue" if kb.open or len(closed) < 3 else "overworld"     # locked, no text: the fade back in
        return s

    kb.advance = lambda n: (None if kb.open else closed.append(n), advance(n))[1]
    ex._state = state
    r = ex.nickname("Pebble")
    assert r["reason"] == "named" and r["state_summary"]["mode"] == "overworld"


def test_the_wait_for_the_field_ends_at_a_text_and_is_bounded():
    for text, waits in (("Take good care of it!", False), ("", True)):
        kb = Keyboard()
        ex, closed = make_exec(kb, read_back=True), []
        read, advance = ex._state, kb.advance

        def state():
            s = read()
            s.text = text
            return s
        kb.advance = lambda n: (None if kb.open else closed.append(n), advance(n))[1]
        ex._state = state
        r = ex.nickname("Pebble")
        keys = len(kb.log)
        assert r["reason"] == "named" and r["state_summary"]["mode"] == "dialogue"
        n = len(closed)
        ex._field_unlocked()
        assert len(closed) - n == (10 if waits else 0) and len(kb.log) == keys          # nothing pressed


def test_every_text_says_the_nickname_question_may_not_come():
    from pipeline import guide, mcp_server
    assert "naming_keyboard when the game asks no question" in mcp_server.catch.__doc__
    assert "if the game asks" in mcp_server.nickname.__doc__
    assert "no yes/no question" in str(guide.help_info("field"))


def _full_party_catch(n_party):
    kb = Keyboard()
    kb.pc_message = True
    ex = make_exec(kb, party=[f"Mate{c}" for c in "abcdef"[:n_party]])
    ex._read_pc = lambda: {"boxes": [{"index": 0, "mons": [{"slot": 0, "mon": NS(
        personality=99, nickname=kb.final, species=1)}] if kb.final and not kb.open else []}]}
    return kb, ex


def test_a_catch_named_with_a_full_party_presses_through_the_sent_to_pc_message():
    kb, ex = _full_party_catch(6)
    r = ex.nickname("Pebble")
    assert r["status"] == "done" and r["reason"] == "named" and r["where"] == "box" and r["sent_to_pc"] is True
    assert not kb.open and kb.log[-1][0] == "A" and kb.bad == []


def test_a_keyboard_still_open_after_ok_without_a_full_party_presses_no_a():
    kb, ex = _full_party_catch(5)
    r = ex.nickname("Pebble")
    assert r["reason"] == "menu_desync" and kb.open and "sent_to_pc" not in r
    ok = max(i for i, (k, p, x, y) in enumerate(kb.log) if k == "A" and x == 8)
    assert [k for k, *_ in kb.log[ok + 1:]] == []


def test_the_sent_to_pc_step_presses_no_a_off_the_ok_cell():
    kb, ex = _full_party_catch(6)
    real = ex.naming.message

    def moved():                                   # something moved the cursor off OK while the message showed
        kb.x, kb.y = 0, 0
        kb.sync()
        return real()

    ex.naming.message = moved
    r = ex.nickname("Pebble")
    assert r["reason"] == "menu_desync" and kb.open and "sent_to_pc" not in r
    ok = max(i for i, (k, p, x, y) in enumerate(kb.log) if k == "A" and x == 8)
    assert kb.log[ok + 1:] == []


def test_a_keyboard_that_closes_while_the_message_settles_gets_no_a():
    kb, ex = _full_party_catch(6)

    def late_close():                              # it was only slow: it closes during the settle wait
        kb.open = kb.pc_wait = False
        kb.sync()
        return ""

    ex.naming.message = late_close
    r = ex.nickname("Pebble")
    assert r["reason"] == "named" and r["where"] == "box"
    ok = min(i for i, (k, p, x, y) in enumerate(kb.log) if k == "A" and x == 8)
    assert kb.log[ok + 1:] == []


def test_a_dropped_ok_with_a_full_party_confirms_but_claims_no_pc():
    kb = Keyboard()                                # a gift: no sent-to-PC message, the OK press is dropped once
    ex = make_exec(kb, party=[f"Mate{c}" for c in "abcdef"], read_back=True)
    real, dropped = kb.press, []

    def press(seq):
        if seq[0].keys[0] == "A" and (kb.x, kb.y) == (8, 2) and not dropped:
            dropped.append(1)
            kb.log.append(("A", kb.page, kb.x, kb.y))
            return 0
        return real(seq)

    kb.press = press
    r = ex.nickname("Pebble")
    assert r["status"] == "done" and r["where"] == "party" and kb.final == "Pebble" and "sent_to_pc" not in r


def test_choose_yes_that_opens_the_keyboard_points_at_nickname():
    kb = Keyboard()
    kb.open = False
    kb.sync()
    ex = make_exec(kb)
    asked = [True]
    real = kb.press

    def press(seq):
        if asked[0] and seq[0].keys[0] == "A":             # YES on "Give a nickname?": the keyboard opens
            asked[0], kb.open = False, True
            kb.sync()
            return 0
        return real(seq)

    kb.press = press
    ex._read = lambda c, p: GameState(frame=0, mode="dialogue" if asked[0] else "unknown", map_group=0, map_num=0,
                                      x=0, y=0, party=[], text="Give a nickname?", prompt_open=asked[0], cursor=0)
    r = ex.choose(0)
    assert r["status"] == "interrupted" and r["reason"] == "naming_keyboard" and "nickname(" in r["hint"]
    assert r["text"] == "Give a nickname?"                 # the pages read on the way, for the log (review A2)
    assert kb.log == []                                    # nothing pressed on the keyboard


# -- the rules -----------------------------------------------------------------------------------------------------
def test_ledger_party_pc_and_dead_names_are_all_taken(env):
    eng = make_engine(env)
    eng.ledger.apply({"id": "e1", "type": "catch", "data": {"personality": 7, "species": 1, "nickname": "Ledgerlad", "level": 3}})
    eng.ledger.apply({"id": "e2", "type": "nickname", "data": {"personality": 8, "name": "Namedone"}})
    eng.ledger.apply({"id": "e3", "type": "gift", "data": {"personality": 9, "species": 1, "nickname": "Departed", "level": 3}})
    eng.ledger.apply({"id": "e4", "type": "death", "data": {"personality": 9}})
    eng.pc_reader = lambda: {"boxes": [{"index": 0, "name": "BOX1", "mons": [{"slot": 0, "mon": mon(5, nick="Boxed")}]}]}
    state = st(party=[mon(1, nick="Partyer")])
    for name in ("ledgerlad", "NAMEDONE", "Departed", "boxed", "PARTYER"):
        out = eng.check("nickname", {"name": name}, state)
        assert out and out.startswith("rule_blocked") and "already" in out, name
    assert eng.check("nickname", {"name": "Fresh"}, state) is None
    assert "empty" in eng.check("nickname", {"name": "  "}, state)


def test_uniqueness_can_be_turned_off(env):
    eng = make_engine(env, nicknames={"unique": False})
    eng.ledger.apply({"id": "e1", "type": "nickname", "data": {"personality": 8, "name": "Same"}})
    assert eng.check("nickname", {"name": "Same"}, st(party=[])) is None


def test_a_catch_without_a_name_is_noted_until_named(env):
    from tests.test_nuzlocke_engine import Sink, end, wild
    eng = make_engine(env)
    sink = Sink()
    party = [mon(100, nick="Starter")]
    wild(eng, sink, species=10, pers=777, party=party)
    end(eng, sink, "caught", party=party)              # the catch is written by the battle's end, with no name
    catch = sink.of("catch")[0][1]
    notes = [c[1] for c in sink.of("rule_note") if c[1].get("note") == "nickname_missing"]
    assert catch["nickname"] is None and [(n["personality"], n["species"]) for n in notes] == [(777, 10)]
    assert eng.ledger.unnamed == {777: 10}
    eng.ledger.apply({"id": "e10", "type": "nickname", "data": {"personality": 777, "name": "Pebble"}})
    assert "pebble" in {n.casefold() for n in eng.ledger.nicknames} and eng.ledger.unnamed == {}


def test_a_dead_member_with_no_nickname_is_named_by_its_species(env):
    eng = make_engine(env)
    eng.ledger.apply({"id": "e1", "type": "gift", "data": {"personality": 9, "species": 258, "nickname": None, "level": 5}})
    eng.ledger.apply({"id": "e2", "type": "death", "data": {"personality": 9, "species": 258}})
    assert eng.ledger.summary()["dead"] == ["species 258"]


def test_guide_has_a_nicknames_topic():
    from pipeline import guide
    t = guide.help_info("nicknames")
    assert "nickname" in t["tools"] and "theme" in t["question"].lower() or "theme" in str(t).lower()


def _step_found():
    from pipeline.rom.discover import Found
    out = Found()
    out.symbols["gMain"] = sym(GMAIN, 1084)
    out.mode_signatures = {"overworld": CB_OVER}
    return out


def test_discovery_step_runs_on_the_keyboard_without_confirming():
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = Keyboard(), _step_found()
    assert step_naming_screen(kb, out, make_rom()), out.pending
    assert out.mode_signatures["naming_screen"] == CB_NAMING and kb.open and kb.bad == []
    assert out.layouts["NamingScreen"]["max_chars"] == 12


def test_discovery_step_on_an_unknown_screen_without_a_keyboard_struct_presses_nothing():
    """An unknown callback2 (the Fly map) with no heap block holding a naming-screen template: no press at all."""
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = Keyboard(), _step_found()
    kb.sync = lambda: None
    struct.pack_into("<I", kb.ew, STRUCT - EW + TMPL, 0)
    assert not step_naming_screen(kb, out, make_rom())
    assert kb.log == [] and "not the keyboard" in out.pending["naming_screen"]


def test_discovery_step_on_a_freed_keyboard_block_presses_nothing():
    """A stale heap block from an earlier keyboard visit (freed; sNamingScreen nulled, only the heap's own links reach
    it) on an unknown screen such as the Fly map: no press, and no signature saved."""
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = Keyboard(), _step_found()
    kb.sync = lambda: None
    struct.pack_into("<H", kb.ew, STRUCT - EW - 16, 0)                      # freed
    assert not step_naming_screen(kb, out, make_rom())
    assert kb.log == [] and "naming_screen" not in out.mode_signatures
    kb, out = Keyboard(), _step_found()
    kb.sync = lambda: None
    struct.pack_into("<I", kb.ew, PTRVAR - EW, 0)                            # still allocated, but no static pointer:
    struct.pack_into("<HHIII", kb.ew, STRUCT - EW - 0x40, 1, 0xA3A3, 0x20, STRUCT - 16, STRUCT - 16)   # heap links only
    assert not step_naming_screen(kb, out, make_rom())
    assert kb.log == [] and "naming_screen" not in out.mode_signatures


def test_discovery_step_saves_the_signature_only_after_the_typing_proof():
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = Keyboard(), _step_found()
    kb.key_A = lambda: None                                                  # A types nothing: not proven a keyboard
    assert not step_naming_screen(kb, out, make_rom())
    assert "naming_screen" not in out.mode_signatures and "sNamingScreen" in out.pending


def test_discovery_step_presses_nothing_off_the_recorded_keyboard():
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = Keyboard(), _step_found()
    out.mode_signatures["naming_screen"] = 0x08123457
    assert not step_naming_screen(kb, out, make_rom())
    assert kb.log == []


# -- finding the keyboard struct (the pointer variable discovery saw can die with the emulator session) --------------
def _garbage_ptr(kb):
    """After an emulator restart the recorded pointer variable reads 0xEEEEEEEE and no RAM word holds the struct."""
    orig = kb.sync

    def sync():
        orig()
        struct.pack_into("<I", kb.ew, PTRVAR - EW, 0xEEEEEEEE)
    kb.sync = sync
    kb.sync()
    return kb


def test_nickname_finds_the_live_keyboard_block_when_the_pointer_variable_is_garbage():
    kb = _garbage_ptr(Keyboard())
    r = make_exec(kb).nickname("Pebble")
    assert r["status"] == "done" and kb.final == "Pebble" and kb.bad == []


@pytest.mark.parametrize("how", ["freed", "no_template", "two_blocks"])
def test_nickname_without_one_live_keyboard_block_presses_nothing(how):
    kb = Keyboard()
    if how == "freed":
        struct.pack_into("<H", kb.ew, STRUCT - EW - 16, 0)
    orig = kb.sync

    def sync():
        orig()
        if how == "no_template":
            struct.pack_into("<I", kb.ew, STRUCT - EW + TMPL, 0)
        if how == "two_blocks":                                              # a second allocated block holding a template
            struct.pack_into("<HHIII", kb.ew, 0x10000 - 16, 1, 0xA3A3, 0x2000, STRUCT - 16, STRUCT - 16)
            struct.pack_into("<I", kb.ew, 0x10000 + TMPL, ROM_BASE + 0x300)
    kb.sync = sync
    kb.sync()
    r = make_exec(kb).nickname("Pebble")
    assert r["status"] == "failed" and r["reason"] == "not_discovered" and kb.log == []


def test_discovery_records_offsets_from_the_heap_blocks_data_not_an_incidental_pointer():
    """A RAM word pointing 0x10 into the struct (closer below the buffer than the struct's start) is not the struct."""
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = Keyboard(), _step_found()
    struct.pack_into("<I", kb.ew, 0x33718, STRUCT + 0x10)
    assert step_naming_screen(kb, out, make_rom()), out.pending
    lay = out.layouts["NamingScreen"]
    assert (lay["buffer_off"], lay["page_off"], lay["template_off"]) == (BUF, PAGE, TMPL)
    assert out.symbols["sNamingScreen"].addr == PTRVAR


def test_discovery_keeps_an_agreeing_complete_pages_map_when_a_page_was_not_typed():
    from pipeline.rom.discover.naming_screen import step_naming_screen
    for old, ok in ((dict(PAGE_VAL), True), ({"upper": 1, "lower": 0, "symbols": 2}, False)):
        kb, out = Keyboard(), _step_found()
        key_a = kb.key_A
        kb.key_A = lambda: None if kb.page == "symbols" else key_a()          # the symbols page's A is dropped
        out.layouts["NamingScreen"] = {"pages": old}
        assert bool(step_naming_screen(kb, out, make_rom())) is ok, out.pending
        assert ("NamingScreen.pages" in out.pending) is not ok
        if ok:
            assert out.layouts["NamingScreen"]["pages"] == PAGE_VAL


class _SelectDropper(Keyboard):
    """Drops the first ``n`` Select presses made after the second Start probe, i.e. in the final page-typing loop."""

    def __init__(self, n):
        super().__init__()
        self.n, self.armed, self.dropped = n, False, 0

    def key_Start(self):
        self.armed = True
        super().key_Start()

    def press(self, seq):
        if self.armed and seq[0].keys[0] == "Select" and self.dropped < self.n:
            self.dropped += 1
            self.log.append(("Select-dropped", self.page, self.x, self.y))
            return 0
        return super().press(seq)


def test_page_typing_without_a_drop_records_all_three_pages():
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = _SelectDropper(0), _step_found()
    assert step_naming_screen(kb, out, make_rom()), out.pending
    assert out.layouts["NamingScreen"]["pages"] == PAGE_VAL and kb.dropped == 0


def test_a_dropped_page_switch_on_the_way_to_a_page_is_replanned_not_lost():
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = _SelectDropper(1), _step_found()
    assert step_naming_screen(kb, out, make_rom()), out.pending
    assert kb.dropped == 1
    assert out.layouts["NamingScreen"]["pages"] == PAGE_VAL and "NamingScreen.pages" not in out.pending
    assert kb.bad == []


def test_a_page_whose_switch_is_always_dropped_ends_pending_after_the_retry_limit():
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = _SelectDropper(10 ** 6), _step_found()
    assert not step_naming_screen(kb, out, make_rom())
    assert "need lower, upper and symbols" in out.pending["NamingScreen.pages"]
    assert kb.dropped <= 8 * 4            # at most 4 re-plans per target page (route = up to 2 Selects), then it moves on


# -- the name buffer and the struct's fields are looked for inside the keyboard's heap block only --------------------
END = STRUCT + 0x2000                     # the block's real end, still below STRUCT + BUF_SPAN


def _also(kb, extra):
    """``extra(kb)`` writes more RAM after every sync."""
    orig = kb.sync
    kb.sync = lambda: (orig(), extra(kb))[0]
    kb.sync()
    return kb


def _typed_at(*addrs):
    """Bytes that go 0xFF -> a character -> 0xFF with the name buffer."""
    def extra(kb):
        for a in addrs:
            kb.ew[a - EW:a - EW + 2] = bytes([0xFC if kb.buf else 0xFF, 0xFF])
    return extra


def test_discovery_ignores_a_typed_byte_and_field_look_alikes_past_the_blocks_end():
    from pipeline.rom.discover.naming_screen import step_naming_screen

    def fields(kb):                                                          # a second page byte and template pointer
        kb.ew[END + 0x20 - EW] = PAGE_VAL[kb.page]
        struct.pack_into("<I", kb.ew, END + 0x24 - EW, ROM_BASE + 0x300)
    kb, out = _also(_also(Keyboard(), _typed_at(END + 0x10)), fields), _step_found()
    assert step_naming_screen(kb, out, make_rom()), out.pending
    lay = out.layouts["NamingScreen"]
    assert (lay["buffer_off"], lay["page_off"], lay["template_off"]) == (BUF, PAGE, TMPL)


@pytest.mark.parametrize("inside", [2, 0])
def test_discovery_stays_pending_unless_one_typed_byte_is_inside_the_block(inside):
    from pipeline.rom.discover.naming_screen import step_naming_screen
    kb, out = _also(Keyboard(), _typed_at(STRUCT + 0x100 if inside else END + 0x10)), _step_found()
    if not inside:                                                           # only the byte past the end follows A and B
        _also(kb, lambda k: k.ew.__setitem__(STRUCT - EW + BUF, 0xFF))
    assert not step_naming_screen(kb, out, make_rom())
    assert f"{inside} of them inside" in out.pending["sNamingScreen"] and "naming_screen" not in out.mode_signatures


@pytest.mark.parametrize("names, said", [
    ({"5.8": "Goldenrod City: Name Rater", "0.1": "Cherrygrove City"}, "Goldenrod City: Name Rater (map 5.8)"),
    ({"9.5": "Slateport City: Name Rater's House"}, "Slateport City: Name Rater's House (map 9.5)"),
    ({"0.1": "Cherrygrove City"}, "the map data names none"),
    (None, "the map data names none")])       # no extracted maps at all
def test_not_on_the_keyboard_says_where_the_name_rater_is_from_the_map_names(names, said):
    kb = Keyboard()
    kb.open = False
    kb.sync()
    ex = make_exec(kb)

    def nav():
        if names is None:
            raise OSError("no world graph")
        return NS(map_names=names)
    ex._nav = nav
    r = ex.nickname("Pebble")
    assert r["reason"] == "not_on_keyboard" and kb.log == []
    assert "Name Rater renames a party" in r["hint"] and r["hint"].endswith(said)
