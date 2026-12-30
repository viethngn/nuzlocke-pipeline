import struct

import pytest

from pipeline.exec.executor import Executor
from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import (
    EWRAM, IWRAM, Found, _pick, find_lock_byte, find_menu_cursor, find_text_buffer,
    find_windows, menu_struct_ok,
)
from pipeline.rom.profile import Profile, Symbol
from pipeline.state.reader import GameState, read_state

OVER = 0x08001001
LOCK, MENU, TEXT, WIN = 0x03000F2C, 0x02000800, 0x02000A00, 0x02000200
SB1, SB2 = 0x02005000, 0x02006000
BOX = 0x02008000                    # window 0's pixel buffer (27x4 tiles, 4bpp)
BOX_BYTES = 27 * 4 * 32
GLYPHS = b"\x11" * 40 + b"\x21\x32" + b"\x11" * (BOX_BYTES - 42)   # dark-gray and shadow pixels on white


def sym(a, n=4):
    return Symbol(a, n, ["t"])


def profile():
    syms = {
        "gPlayerParty": sym(0x02000C00, 600), "gPlayerPartyCount": sym(0x02000B00, 1),
        "gSaveBlock1Ptr": sym(0x03000000), "gSaveBlock2Ptr": sym(0x03000004),
        "gMain": sym(0x03000100, 1084), "sb1.pos": sym(0), "sb1.location": sym(4, 8),
        "sb2.playerName": sym(0, 8),
        "sLockFieldControls": sym(LOCK, 1), "sMenu": sym(MENU, 12),
        "gStringVar4": sym(TEXT, 0x3E8), "gWindows": sym(WIN, 384),
    }
    return Profile(rom_id="t", sha1="", base="x", layout="vanilla", symbols=syms,
                   mode_signatures={"overworld": OVER, "battle": 0x08002001})


class Mem:
    def __init__(self, lock=0, cursor=1, wid=3, bg=0, text="Hi there", cb2=OVER, box=GLYPHS, n=2, shape=(6, 4)):
        m = self.mem = {}
        m[0x03000000] = struct.pack("<I", SB1)
        m[0x03000004] = struct.pack("<I", SB2)
        m[0x02000B00] = b"\0"
        m[0x02000C00] = bytes(600)
        m[0x03000100] = struct.pack("<II", 0, cb2)
        m[SB1] = struct.pack("<HH", 1, 2)
        m[SB1 + 4] = bytes([1, 1])
        m[SB2] = encode_text("ABC").ljust(8, b"\xff")
        m[LOCK] = bytes([lock])
        m[MENU] = bytes([0, 0, cursor, 0, n - 1, wid, 0, 0, 0, 0, 0, 0])
        m[TEXT] = encode_text(text).ljust(1000, b"\xff")
        wins = bytearray(b"\xff" * 12 * 32)
        wins[wid * 12] = bg if bg != 0 else 0xFF
        wins[wid * 12 + 3: wid * 12 + 5] = bytes(shape)   # width, height in tiles (default: a yes/no window)
        if box is not None:      # the field message box: window 0 on bg 0, its pixels at BOX
            wins[0:12] = bytes([0, 2, 15, 27, 4, 15, 1, 0]) + struct.pack("<I", BOX)
            m[BOX] = box
        m[WIN] = bytes(wins)
        self.trips = 0

    def _r(self, a, n):
        for b, d in self.mem.items():
            if b <= a and a + n <= b + len(d):
                return d[a - b: a - b + n]
        raise AssertionError(f"unmapped {a:#x}")

    def read_many(self, rs):
        self.trips += 1
        return [self._r(a, n) for a, n in rs]

    def batch(self, cmds):
        self.trips += 1
        return [{"frame": 1} if c == "ping" else [self._r(a, n).hex() for a, n in k["ranges"]]
                for c, k in cmds]


def test_mode_dialogue_when_locked():
    m = Mem(lock=1, text="Hello\nthere")
    st = read_state(m, profile())
    assert st.mode == "dialogue" and st.text == "Hello\nthere" and not st.prompt_open
    assert m.trips == 2
    assert st.summary()["text"] == "Hello\nthere"


def test_closed_box_text_is_stale():
    """The nurse's "We hope to see you again!" stayed in gStringVar4 while a trainer walked up (tides-01 e000442):
    once the box is closed (window 0 cleared to PIXEL_FILL(1), or freshly zeroed after a battle) no text is current."""
    for box in (b"\x11" * BOX_BYTES, bytes(BOX_BYTES)):
        st = read_state(Mem(lock=1, text="We hope to see you again!", box=box), profile())
        assert st.mode == "dialogue" and st.text == ""
        assert st.summary()["text"] == ""
    assert read_state(Mem(lock=1, text="Berlioz used the\nPoké Ball.", box=None), profile()).text == ""


def test_long_message_reads_whole():
    """The Gym Guide's speech was cut at 256 bytes (audit r2 #16): gStringVar4 holds up to 1000."""
    text = "The door at the left leads on. " * 20       # 620 characters
    st = read_state(Mem(lock=1, text=text), profile())
    assert st.text == text and st.box_sig is not None


def test_mode_overworld_unlocked_and_prompt_flag():
    st = read_state(Mem(lock=0, bg=1), profile())
    assert st.mode == "overworld" and st.text == "" and not st.prompt_open
    st = read_state(Mem(lock=1, bg=1, cursor=2), profile())
    assert st.mode == "dialogue" and st.prompt_open and st.cursor == 2


def test_prompt_open_rules_out_only_a_message_box_wide_window():
    # measured false prompts: the 27x4 field message box named by a stale sMenu (speech n=1, Match Call n=2)
    assert not read_state(Mem(lock=1, bg=1, n=1, shape=(27, 4)), profile()).prompt_open
    assert not read_state(Mem(lock=1, bg=1, n=2, shape=(27, 4)), profile()).prompt_open
    # measured real prompts: yes/no 5x4, bag USE/CANCEL 7x4, party submenu 10x6
    assert read_state(Mem(lock=1, bg=1, n=2, shape=(5, 4)), profile()).prompt_open
    assert read_state(Mem(lock=1, bg=1, n=2, shape=(7, 4)), profile()).prompt_open
    assert read_state(Mem(lock=1, bg=1, n=3, shape=(10, 6)), profile()).prompt_open
    # height is not 2 per entry: a 2-column grid and a scrolling list are still prompts
    assert read_state(Mem(lock=1, bg=1, n=4, shape=(12, 4)), profile()).prompt_open
    assert read_state(Mem(lock=1, bg=1, n=8, shape=(10, 12)), profile()).prompt_open


def test_mode_needs_overworld_callback_and_symbols():
    assert read_state(Mem(lock=1, cb2=0x08009999), profile()).mode == "unknown"
    assert read_state(Mem(lock=1, cb2=0x08002001), profile()).mode == "battle"
    p = profile()
    del p.symbols["sMenu"]
    assert read_state(Mem(lock=1), p).mode == "overworld"


# -- executor ----------------------------------------------------------------
class Sim:
    def __init__(self, texts, prompt_at=None, cursor=0, paging=False):
        self.texts = texts          # one dialogue page per A press
        self.paging = paging        # window 0's pixels change on every press (a new page of one long message)
        self.i = 0
        self.prompt_at = prompt_at
        self.cursor = cursor
        self.presses = []
        self.after_prompt = None

    def press(self, seq):
        k = seq[0].keys[0]
        self.presses.append(k)
        if k == "A":
            if self.prompt_open():
                self.prompt_at = None
                if self.after_prompt:
                    self.after_prompt(self)
            self.i += 1
        elif k == "Down":
            self.cursor += 1
        elif k == "Up":
            self.cursor -= 1

    def advance(self, n):
        pass

    def prompt_open(self):
        return self.prompt_at is not None and self.i == self.prompt_at

    def read(self, c, p):
        locked = self.i < len(self.texts)
        return GameState(frame=0, mode="dialogue" if locked else "overworld", map_group=0,
                         map_num=0, x=0, y=0, text=self.texts[self.i] if locked else "",
                         prompt_open=locked and self.prompt_open(), cursor=self.cursor,
                         box_sig=self.i if self.paging else 7)


def ex(sim):
    return Executor(sim, None, None, reader=sim.read)


def test_advance_done_when_unlocked():
    sim = Sim(["one", "two", "three"])
    r = ex(sim).advance_dialog()
    assert r["status"] == "done" and sim.presses == ["A"] * 3
    assert r["hint"] == "one\ntwo\nthree"


def test_advance_stops_at_prompt_without_pressing_a():
    sim = Sim(["Booted up", "ITEM STORAGE"], prompt_at=1)
    r = ex(sim).advance_dialog()
    assert r["status"] == "interrupted" and r["reason"] == "choice_prompt"
    assert sim.presses == ["A"]
    assert r["hint"].endswith("ITEM STORAGE")
    assert ex(sim).advance_dialog()["reason"] == "choice_prompt"
    assert sim.presses == ["A"]


def test_advance_budget():
    r = ex(Sim(["x"] * 10)).advance_dialog(max_presses=3)
    assert r["reason"] == "step_budget"


def test_advance_runs_through_long_story_scene():
    """Mom's scene (tides-01 e000361..e000368) took 47 presses: a scene whose text keeps changing is not cut at 40."""
    pages = [f"page {i // 2}" for i in range(60)]          # two presses per message, 30 messages
    sim = Sim(pages)
    r = ex(sim).advance_dialog()
    assert r["status"] == "done" and len(sim.presses) == 60


def test_advance_stops_when_text_stops_changing():
    """No new text for STALL_PRESSES presses (a screen A does not close): stop instead of pressing on."""
    from pipeline.exec.dialogue import STALL_PRESSES
    sim = Sim(["same"] * 100)
    r = ex(sim).advance_dialog()
    assert r["reason"] == "step_budget" and len(sim.presses) == STALL_PRESSES


def test_advance_pages_one_long_message():
    """One long message is one gStringVar4 string over many pages: a new page (window 0 redrawn) is progress."""
    from pipeline.exec.dialogue import STALL_PRESSES
    sim = Sim(["one long\nspeech\n" * 15] * (STALL_PRESSES + 5), paging=True)
    r = ex(sim).advance_dialog()
    assert r["status"] == "done" and r["reason"] == "closed" and len(sim.presses) == STALL_PRESSES + 5


def test_redraws_count_as_pages_only_as_often_as_the_message_breaks():
    """The blinking arrow redraws window 0 on almost every press: on a screen A does not move on, a message with one
    break earns one extra press, not MAX_PRESSES."""
    from pipeline.exec.dialogue import STALL_PRESSES
    sim = Sim(["Stuck here\nfor good"] * 300, paging=True)
    r = ex(sim).advance_dialog()
    assert r["reason"] == "step_budget" and len(sim.presses) == STALL_PRESSES + 1


def test_choose_moves_cursor_then_a():
    sim = Sim(["Menu", "Bye"], prompt_at=0, cursor=0)
    sim.after_prompt = lambda s: None
    r = ex(sim).choose(2)
    assert sim.presses[:3] == ["Down", "Down", "A"]
    assert r["status"] == "done"
    sim = Sim(["Menu"], prompt_at=0, cursor=2)
    ex(sim).choose(0)
    assert sim.presses[:3] == ["Up", "Up", "A"]


def _with(st, **kw):
    for k, v in kw.items():
        setattr(st, k, v)
    return st


def _named(names, cursor=0):
    """A prompt whose list has these names (None: not read)."""
    sim = Sim(["Menu", "Bye"], prompt_at=0, cursor=cursor)
    read = sim.read
    sim.read = lambda c, p: _with(read(c, p), options=names, choices=len(names or [0, 0]))
    return sim


@pytest.mark.parametrize("names, option, at", [
    (["REPEL", "MAX REPEL", "CANCEL"], " max repel ", 1), (["2", "5", "10", "EXIT"], "5", 1), (["2", "5", "10", "EXIT"], 2, 2),
    (["TEA", "TEA", "EXIT"], "exit", 2), (["TEA", "TEA", "EXIT"], 1, 1),
    (["A", None, "C"], "C", 2), (None, 1, 1), (None, "1", 1), ([f"F{i}" for i in range(12)], "f11", 11)])
def test_choose_takes_an_options_name_or_its_index(names, option, at):
    sim = _named(names)
    assert ex(sim).choose(option)["status"] == "done"
    assert sim.presses[:at + 1] == ["Down"] * at + ["A"]


@pytest.mark.parametrize("names, option, said", [
    (["REPEL", "MAX REPEL"], "SUPER REPEL", "no option"), (["REPEL", "MAX REPEL"], "MAX", "no option"),
    (["TEA", "Tea"], "tea", "2 options"), (["TEA", "MILK"], "", "no option"), (["TEA", "MILK"], "-1", "no option"),
    (["A", None], "None", "no option"), (None, "YES", "cannot be read")])
def test_choose_presses_nothing_for_a_name_that_is_not_one_options(names, option, said):
    sim = _named(names)
    r = ex(sim).choose(option)
    assert (r["status"], r["reason"]) == ("failed", "bad_option") and said in r["hint"] and sim.presses == []


def test_the_choose_tool_takes_a_number_and_a_string():
    import asyncio

    from pipeline.mcp_server import mcp
    tool = next(t for t in asyncio.run(mcp.list_tools()) if t.name == "choose")
    assert {x["type"] for x in tool.input_schema["properties"]["option"]["anyOf"]} == {"integer", "string"}


def test_choose_requires_prompt():
    sim = Sim(["Hello"])
    r = ex(sim).choose(0)
    assert r["status"] == "failed" and r["reason"] == "no_prompt" and sim.presses == []


def _world(warps=(), doors=(), arrow=None):
    """A WorldCache stand-in: warp events at `warps`, door behaviours at `doors`, an arrow warp `arrow` = (x, y, mb)."""
    from types import SimpleNamespace as NS
    from pipeline.world import behaviors as B

    def behavior(x, y):
        if arrow and (x, y) == arrow[:2]:
            return arrow[2]
        return B.MB_NON_ANIMATED_DOOR if (x, y) in doors else 0
    world = NS(map=NS(warps=[NS(x=x, y=y) for x, y in warps]), in_bounds=lambda x, y: True, behavior=behavior)
    return NS(get=lambda *a: world)


def exw(sim, **kw):
    e = ex(sim)
    e.world_cache = _world(**kw)
    return e


def test_interact_turns_then_a_then_advances():
    sim = Sim([])
    sim.read = lambda c, p: GameState(
        frame=0, mode="dialogue" if 1 <= sim.presses.count("A") < 2 else "overworld",
        map_group=0, map_num=0, x=0, y=0, facing="down", text="Hi")
    r = exw(sim).interact("up")
    assert sim.presses == ["Up", "A", "A"] and r["status"] == "done"
    assert r["hint"] == "Hi"


def test_interact_already_facing_presses_no_direction():
    sim = Sim([])
    sim.read = lambda c, p: GameState(
        frame=0, mode="dialogue" if 1 <= sim.presses.count("A") < 2 else "overworld",
        map_group=0, map_num=0, x=0, y=0, facing="up", text="Hi")
    r = ex(sim).interact("up")
    assert sim.presses == ["A", "A"] and r["status"] == "done"


def test_interact_stops_when_the_tap_moved_the_player():
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="overworld", map_group=0, map_num=0,
                                      x=0, y=-sim.presses.count("Up"), facing="down")
    r = exw(sim).interact("up")
    assert r["status"] == "interrupted" and r["reason"] == "moved" and r["map_changed"] is False
    assert "A" not in sim.presses and "(0, 0)" in r["hint"] and "(0, -1)" in r["hint"]


def test_interact_says_when_the_tap_changed_the_map():
    """Live (task 24 check 1f): the step landed on a warp ~50 frames before the map changed; the result named the old
    map and did not say the map changed."""
    sim = Sim([])
    sim.waited = 0
    sim.advance = lambda n: setattr(sim, "waited", sim.waited + n)
    sim.read = lambda c, p: GameState(frame=0, mode="overworld", map_group=0, map_num=11 if sim.waited < 50 else 3,
                                      x=2, y=11 - sim.presses.count("Up"), facing="down")
    r = exw(sim).interact("up")
    assert (r["status"], r["reason"], r["map_changed"]) == ("interrupted", "moved", True), r
    assert "the map changed" in r["hint"] and sim.presses == ["Up"]


def test_interact_never_presses_toward_a_door():
    """Live (task 24 check 1f, item 156): facing down below the Dewford Center door, interact("up") tapped Up and the
    door warp took the player inside. Up toward a door warps whatever the facing."""
    for kw in ({"warps": [(0, -1)], "doors": [(0, -1)]}, {"doors": [(0, -1)]}):    # a warp event on a plain tile is no door (380)
        sim = Sim([])
        sim.read = lambda c, p: GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=0, y=0, facing="down")
        r = exw(sim, **kw).interact("up")
        assert (r["status"], r["reason"]) == ("failed", "door_ahead") and sim.presses == [], (kw, r)
        assert "(0, -1)" in r["hint"] and "walk_to" in r["hint"]


def test_interact_never_presses_along_an_arrow_warp_underfoot():
    from pipeline.world import behaviors as B
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=0, y=0, facing="up")
    r = exw(sim, arrow=(0, 0, B.MB_SOUTH_ARROW_WARP)).interact("down")
    assert (r["status"], r["reason"]) == ("failed", "door_ahead") and sim.presses == [], r


def test_interact_already_facing_a_door_presses_only_a():
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=0, y=0, facing="up")
    r = exw(sim, doors=[(0, -1)]).interact("up")
    assert sim.presses == ["A"] and (r["status"], r["reason"]) == ("done", "no_dialogue"), r


def test_interact_with_unread_tiles_presses_nothing():
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=0, y=0, facing="down")
    r = ex(sim).interact("up")                    # no profile: the world cannot be read
    assert (r["status"], r["reason"]) == ("failed", "tiles_unread") and sim.presses == [], r


def test_interact_says_when_the_a_press_moved_the_player():
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="overworld", map_group=0, map_num=0,
                                      x=sim.presses.count("A"), y=0, facing="up")
    r = ex(sim).interact("up")
    assert (r["status"], r["reason"], r["map_changed"]) == ("interrupted", "moved", False), r


def _unknown(sim):
    sim.read = lambda c, p: GameState(frame=0, mode="unknown", map_group=0, map_num=0, x=0, y=0)
    return sim


def test_choose_on_unknown_screen_points_to_look():
    sim = _unknown(Sim([]))
    r = ex(sim).choose(0)
    assert r["reason"] == "no_prompt" and sim.presses == []
    assert "`look`" in r["hint"] and "new_game" in r["hint"]
    assert "hint" not in ex(Sim(["Hello"])).choose(0)  # a field dialogue without a prompt stays as it was


def test_advance_script_lock_on_unknown_screen_points_to_look():
    sim = _unknown(Sim([]))
    r = ex(sim).advance_dialog()
    assert r["reason"] == "script_lock" and sim.presses == []
    assert "`look`" in r["hint"] and "new_game" in r["hint"]


def test_a_shops_buy_list_points_to_buy_not_to_a_new_game():
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="unknown", map_group=0, map_num=0, x=0, y=0, screen="mart_list")
    for r in (ex(sim).advance_dialog(), ex(sim).choose(0)):
        assert "buy(item, qty)" in r["hint"] and "new_game" not in r["hint"] and sim.presses == [], r
    said = ex(sim)._not_walkable(sim.read(None, None))[3]
    assert "buy(item, qty)" in said and "new_game" not in said


def test_a_locked_field_is_named_for_what_holds_it():
    """_not_walkable (walk_to, buy, use_item, ...): the start menu, a call and a lock without text are three things."""
    def said(call_unread=False, **kw):
        st = GameState(frame=0, mode="dialogue", map_group=0, map_num=0, x=0, y=0, **kw)
        st.call_unread = call_unread
        sim = Sim([])
        sim.read = lambda c, p: st
        return ex(sim)._not_walkable(st)[3]
    menu = said(prompt_open=True, screen="start_menu")
    assert "start menu is open" in menu and "choose" not in menu
    for call in (said(screen="match_call"), said(call_unread=True)):
        assert "phone call is open" in call and "cutscene" not in call
    assert "no message text is on screen" in said() and "call" not in said()
    assert "choose(n)" in said(prompt_open=True)


def test_a_script_that_opens_the_party_screen_says_so():
    """odyssey-01-6 e023379: the relearner's "Which POKéMON needs tutoring?" opens the party screen (mode unknown)."""
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="unknown", map_group=0, map_num=0, x=0, y=0, screen="party_menu")
    r = ex(sim).advance_dialog()
    assert r["reason"] == "script_lock" and sim.presses == [] and "party screen" in r["hint"], r


def test_advance_into_a_trainer_battle_says_battle_not_unknown_scene():
    """tides-03 e000427: the trainer's text, then the battle intro reads `unknown` for longer than a plain scene poll."""
    for unknown_polls, reason in ((15, "battle"), (10_000, "script_lock")):
        sim = Sim(["Hahah! Our eyes met!"])
        sim.polls = 0
        def read(c, p, sim=sim, n=unknown_polls):
            if sim.i < 1:
                return Sim.read(sim, c, p)
            sim.polls += 1
            return GameState(frame=0, mode="unknown" if sim.polls <= n else "battle", map_group=0, map_num=0, x=0, y=0)
        sim.read = read
        r = ex(sim).advance_dialog()
        assert r["reason"] == reason and sim.presses == ["A"], r
        if reason == "battle":
            assert "new_game" not in (r.get("hint") or "")      # mcp_server._with_battle_hint adds battle_turn
        else:       # bounded: a real unknown scene after text still ends with the look hint
            assert "new_game" in r["hint"] and sim.polls < 100


def test_interact_no_dialogue():
    sim = Sim([])
    r = ex(sim).interact()
    assert r["status"] == "done" and r["reason"] == "no_dialogue" and sim.presses == ["A"]


# -- discovery finders ---------------------------------------------------------
def snap(iw=None, ew=None):
    return {EWRAM[0]: bytes(ew or bytearray(0x1000)), IWRAM[0]: bytes(iw or bytearray(0x1000))}


def with_bytes(base, items, size=0x1000):
    b = bytearray(size)
    for off, val in items.items():
        b[off] = val
    return b


def test_find_lock_byte():
    s = [snap(iw=with_bytes(0, {0x10: v, 0x20: 1 if i in (1, 2, 3) else 0}))
         for i, v in enumerate([0, 1, 1, 1, 1, 0])]
    assert find_lock_byte(s) == [IWRAM[0] + 0x10]


def test_find_text_buffer():
    ew = bytearray(0x1000)
    msg = encode_text("ABC")[:-1] + encode_text(" booted up the PC.")
    ew[0x100:0x100 + len(msg)] = msg
    ew[0x300:0x303] = encode_text("ABC")[:-1]           # a lone name copy: not a match
    far = encode_text("ABC")[:-1] + b"\0" * 60 + encode_text("booted up the PC")
    ew[0x400:0x400 + len(far)] = far                      # too far apart
    assert find_text_buffer(bytes(ew), "ABC") == [EWRAM[0] + 0x100]


def test_find_menu_cursor_and_struct():
    def s(v, noise):
        ew = bytearray(0x1000)
        ew[0x50:0x56] = bytes([0, 0, v, 0, 2, 3])
        ew[0x80] = noise
        return snap(ew=ew)
    s2, s3, s4 = s(0, 5), s(1, 5), s(0, 5)
    cands = find_menu_cursor(s2, s3, s4)
    assert EWRAM[0] + 0x52 in cands
    ok = [a for a in cands if menu_struct_ok(s2, a)]
    assert ok == [EWRAM[0] + 0x52]


def test_find_windows():
    def mk(entry_bg):
        ew = bytearray(0x1000)
        for k in range(32):
            ew[0x200 + k * 12] = 0xFF
        ew[0x200 + 3 * 12] = entry_bg
        return snap(ew=ew)
    got = find_windows(mk(1), mk(0xFF), 3)
    assert EWRAM[0] + 0x200 in got


def test_pick_prefers_unique_or_dominant_near_prior():
    assert _pick([5], 100) == 5
    assert _pick([0x1000, 0x9000], 0x1100) == 0x1000
    assert _pick([0x1000, 0x1200], 0x1100) is None


def test_pick_lone_candidate_must_share_the_prior_region():
    """Live run 3: a lone sMenu at IWRAM 0x03000B7C was kept against the EWRAM prior; every later dialogue step crashed.
    Seaglass's sMenu (0x02018AD4) is far from the prior but in EWRAM: still kept."""
    assert _pick([0x03000B7C], 0x0203CD90) is None
    assert _pick([0x02018AD4], 0x0203CD90) == 0x02018AD4


class PcClient:
    """Fake emulator for the bedroom PC: A -> message, A -> menu, Down/Up move, B closes."""

    def __init__(self):
        self.ew = bytearray(EWRAM[1])
        self.iw = bytearray(IWRAM[1])
        self.phase = "idle"
        self.cursor = 0
        self.presses = []
        self.menu_open_a_presses = 0
        sb2 = SB2 - EWRAM[0]
        self.ew[sb2:sb2 + 8] = encode_text("ABC").ljust(8, b"\xff")
        self.iw[0x4:0x8] = struct.pack("<I", SB2)
        self.iw[0x0:0x4] = struct.pack("<I", SB1)
        self._sync()

    def _sync(self):
        lock = 1 if self.phase in ("msg", "menu") else 0
        self.iw[LOCK - IWRAM[0]] = lock
        t = TEXT - EWRAM[0]
        msg = encode_text("ABC booted up the PC.") if self.phase != "idle" else b"\xff"
        self.ew[t:t + 0x40] = msg.ljust(0x40, b"\xff")
        for k in range(32):
            self.ew[WIN - EWRAM[0] + k * 12] = 0xFF
        if self.phase == "menu":
            self.ew[WIN - EWRAM[0] + 3 * 12] = 0
        m = MENU - EWRAM[0]
        self.ew[m:m + 12] = bytes([0, 0, self.cursor, 0, 2, 3, 0, 0, 0, 0, 0, 0])

    def advance(self, n):
        pass

    def press(self, seq):
        k = seq[0].keys[0]
        self.presses.append((k, self.phase))
        if k == "A":
            self.phase = {"idle": "msg", "msg": "menu", "menu": "menu"}[self.phase]
        elif k == "Down" and self.phase == "menu":
            self.cursor += 1
        elif k == "Up" and self.phase == "menu":
            self.cursor -= 1
        elif k == "B" and self.phase in ("menu", "msg"):
            self.phase, self.cursor = "idle", 0
        self._sync()

    def read(self, addr, n):
        return self.read_many([(addr, n)])[0]

    def read_many(self, rs):
        out = []
        for a, n in rs:
            mem, base = (self.ew, EWRAM[0]) if a < IWRAM[0] else (self.iw, IWRAM[0])
            out.append(bytes(mem[a - base:a - base + n]))
        return out


def test_step_dialogue_never_presses_a_with_menu_open():
    from pipeline.rom.discover import step_dialogue
    c = PcClient()
    out = Found()
    out.symbols["gSaveBlock2Ptr"] = sym(0x03000004)
    out.symbols["sb2.playerName"] = sym(0, 8)
    asked = []
    ok = step_dialogue(c, lambda q: asked.append(q) or "", out)
    assert ok, out.pending
    assert out.symbols["sLockFieldControls"].addr == LOCK
    assert out.symbols["gStringVar4"].addr == TEXT
    assert out.symbols["sMenu"].addr == MENU
    assert out.symbols["gWindows"].addr == WIN
    assert asked == ["Stand facing the PC in your bedroom, then press Enter"]
    assert [p for p in c.presses if p[0] == "A" and p[1] == "menu"] == []


class SilentPcClient(PcClient):
    """A PC whose boot line never matches (another hack's wording, or a different name)."""

    def _sync(self):
        super()._sync()
        t = TEXT - EWRAM[0]
        self.ew[t:t + 0x40] = b"\xff" * 0x40


def test_step_dialogue_without_pc_text_presses_a_once_then_only_b():
    from pipeline.rom.discover import step_dialogue
    c = SilentPcClient()
    out = Found()
    out.symbols["gSaveBlock2Ptr"] = sym(0x03000004)
    out.symbols["sb2.playerName"] = sym(0, 8)
    assert step_dialogue(c, lambda q: "", out) is False
    keys = [k for k, _ in c.presses]
    assert keys[0] == "A" and keys.count("A") == 1 and set(keys[1:]) == {"B"}
    assert "booted up the PC" in out.pending["dialogue"]
    assert "sMenu" not in out.symbols


def test_interact_with_an_unread_facing_reads_again_then_refuses():
    """Review: facing None and already facing that way, a tap would step with no sight, warp or encounter check."""
    sim = Sim([])
    reads = []
    sim.read = lambda c, p: reads.append(1) or GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=0, y=0,
                                                          facing=None if len(reads) < 3 else "up")
    r = exw(sim).interact("down")
    assert (r["status"], r["reason"]) == ("failed", "facing_unknown") and sim.presses == [], r
    reads.clear()                                  # read once more: the second read has it
    sim.read = lambda c, p: reads.append(1) or GameState(
        frame=0, mode="dialogue" if 1 <= sim.presses.count("A") < 2 else "overworld", map_group=0, map_num=0,
        x=0, y=0, facing=None if len(reads) < 2 else "up", text="Hi")
    r = exw(sim).interact("down")
    assert sim.presses == ["Down", "A", "A"] and r["status"] == "done", r


def test_interact_off_the_field_says_what_the_screen_is_like_the_walk_tools():
    """Live: interact() at the title screen failed not_in_overworld with no hint, while walk_to named the title screen."""
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="unknown", map_group=0, map_num=0, x=0, y=0)
    r = exw(sim).interact()
    assert (r["status"], r["reason"]) == ("failed", "not_in_overworld") and sim.presses == []
    assert "title screen" in r["hint"] and 'help("new_game")' in r["hint"]


# -- the Match Call (fix round 5 task 7) -----------------------------------------------------------------------------
class CallSim:
    """A Match Call: its "……" page, then `pages` pages of one gStringVar4 message, each printing for a poll before it
    waits for A; then the hang-up (window cleared, then removed while the lock holds) and the field. A press on a
    screen that does not wait is recorded as blind."""

    def __init__(self, pages):
        self.msg = "\n".join(f"call page {i}" for i in range(pages))
        self.seq = [("match_call", "", False, -1), ("match_call", "", True, -1)]
        for i in range(pages):
            self.seq += [("match_call", self.msg, False, i), ("match_call", self.msg, True, i)]
        self.seq += [("match_call", "", False, 99), (None, "", False, 99), (None, "", False, 99)]
        self.i, self.presses, self.blind = 0, [], 0

    def press(self, seq):
        self.presses.append(seq[0].keys[0])
        if self.i < len(self.seq) and self.seq[self.i][2]:
            self.i += 1
        else:
            self.blind += 1

    def advance(self, n):
        if self.i < len(self.seq) and not self.seq[self.i][2]:
            self.i += 1

    def read(self, c, p):
        if self.i >= len(self.seq):
            return GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=0, y=0)
        screen, text, waits, page = self.seq[self.i]
        return GameState(frame=0, mode="dialogue", map_group=0, map_num=0, x=0, y=0, text=text, box_sig=page,
                         screen=screen, call_waits=waits)


def test_a_match_call_is_paged_to_its_end_pressing_only_where_a_page_waits():
    sim = CallSim(25)
    r = ex(sim).advance_dialog()
    assert r["status"] == "done" and r["reason"] == "closed"
    assert r["hint"] == sim.msg and len(r["hint"].split("\n")) == 25 and "Registered" not in r["hint"]
    assert sim.presses == ["A"] * 26 and sim.blind == 0           # the "……" page and 25 message pages


def test_a_match_call_stops_at_its_press_budget():
    from pipeline.exec.dialogue import MATCH_CALL_PRESSES
    sim = CallSim(80)
    r = ex(sim).advance_dialog()
    assert r["reason"] == "step_budget" and len(sim.presses) == MATCH_CALL_PRESSES and sim.blind == 0


def test_advance_stops_at_the_start_menu_without_pressing_a():     # note 344
    from types import SimpleNamespace as NS
    sim = Sim(["Mom: take care!", "2:36"], prompt_at=1)     # the start menu: its clock reads as text, its list as a prompt
    e = ex(sim)
    e._menus_cache = NS(screen=lambda: "start_menu" if sim.i == 1 else "overworld")
    r = e.advance_dialog()
    assert (r["status"], r["reason"]) == ("interrupted", "menu_open") and sim.presses == ["A"]
    assert r["hint"].startswith("Mom: take care!\n") and r["hint"].endswith('press_buttons(["B"]) closes it')
    assert r["state_summary"]["mode"] == "menu" and r["state_summary"]["menu"] == "start"


def test_advance_hint_leaves_out_the_start_menus_clock():     # note 344
    from types import SimpleNamespace as NS
    sim = Sim(["Mom: take care!", "2:36"], prompt_at=1)
    e = ex(sim)
    e._menus_cache = NS(screen=lambda: "start_menu" if sim.i == 1 else "overworld")
    assert "2:36" not in e.advance_dialog()["hint"]


# -- print wait, B loop, pret tie-break, menu closed (D-361 vanilla Emerald) ---------
VANILLA_SHA1 = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"
SCRIPT_CTX = 0x03000E40      # vanilla sGlobalScriptContext: a script byte that mimics the lock for a press


class PrintClient:
    """EWRAM only: poll k < new_polls writes a fresh byte; later polls only toggle byte 0 (already seen)."""

    def __init__(self, new_polls):
        self.ew, self.new_polls, self.advances, self.frames = bytearray(EWRAM[1]), new_polls, 0, 0

    def advance(self, n):
        k, self.advances, self.frames = self.advances, self.advances + 1, self.frames + n
        if k < self.new_polls:
            self.ew[k] = 1
        else:
            self.ew[0] ^= 1

    def read_many(self, rs):
        return [bytes(self.ew[a - EWRAM[0]:a - EWRAM[0] + n]) for a, n in rs]


def test_wait_printed_returns_once_only_seen_bytes_change():
    from pipeline.rom.discover.dialogue import PRINT_POLL, _wait_printed
    c = PrintClient(new_polls=5)
    _wait_printed(c)
    assert c.advances == 6 and c.frames == 6 * PRINT_POLL      # five printing polls, then the first idle one


def test_wait_printed_needs_three_polls_even_when_idle_at_once():
    from pipeline.rom.discover.dialogue import _wait_printed
    c = PrintClient(new_polls=0)
    _wait_printed(c)
    assert c.advances == 3


def test_wait_printed_times_out_when_it_never_settles():
    from pipeline.rom.discover.dialogue import PRINT_POLLS, _wait_printed
    c = PrintClient(new_polls=10_000)
    _wait_printed(c)
    assert c.advances == PRINT_POLLS == 30


class ScriptByteClient(PcClient):
    """PcClient plus a script byte that is 0 only at the second B press: a one-press candidate."""

    def __init__(self):
        self.bs = 0
        super().__init__()

    def _sync(self):
        super()._sync()
        self.iw[SCRIPT_CTX - IWRAM[0]] = 1 if self.phase != "idle" or self.bs not in (0, 2) else 0

    def press(self, seq):
        self.bs += seq[0].keys[0] == "B"
        super().press(seq)


def _found():
    out = Found()
    out.symbols["gSaveBlock2Ptr"] = sym(0x03000004)
    out.symbols["sb2.playerName"] = sym(0, 8)
    return out


def test_a_one_press_candidate_does_not_end_the_b_loop():
    from pipeline.rom.discover import step_dialogue
    c, out = ScriptByteClient(), _found()
    out.sha1 = ""                                        # no pret help: only the loop can separate them
    assert step_dialogue(c, lambda q: "", out), out.pending
    assert out.symbols["sLockFieldControls"].addr == LOCK
    assert [k for k, _ in c.presses].count("B") == 4     # [lock], [lock, ctx], [lock], [lock]: equal twice
    assert [p for p in c.presses if p[0] == "A" and p[1] == "menu"] == []


def test_record_breaks_a_lock_tie_with_pret_symbols():
    from pipeline.rom.discover.dialogue import _record
    out = Found(sha1=VANILLA_SHA1)
    got = _record(out, "sLockFieldControls", [SCRIPT_CTX, LOCK], 1, "why")
    assert got == LOCK and out.symbols["sLockFieldControls"].addr == LOCK
    assert any("pret symbols" in e for e in out.symbols["sLockFieldControls"].evidence)
    assert "sLockFieldControls" not in out.pending


def test_record_leaves_a_lock_tie_pending_without_a_sha1():
    from pipeline.rom.discover.dialogue import _record
    out = Found(sha1="")
    assert _record(out, "sLockFieldControls", [SCRIPT_CTX, LOCK], 1, "why") is None
    assert "sLockFieldControls" in out.pending and "sLockFieldControls" not in out.symbols


class LateCloseClient(PcClient):
    """The menu needs 10 B presses to close: more than the B loop's 8."""

    def __init__(self):
        self.bs = 0
        super().__init__()

    def press(self, seq):
        if seq[0].keys[0] == "B" and self.phase != "idle" and self.bs < 9:
            self.bs += 1
            self.presses.append(("B", self.phase))
            return
        super().press(seq)


def test_step_leaves_the_lock_byte_at_zero():
    from pipeline.rom.discover import step_dialogue
    c, out = PcClient(), _found()
    assert step_dialogue(c, lambda q: "", out), out.pending
    assert c.iw[LOCK - IWRAM[0]] == 0 and c.phase == "idle"


def test_step_keeps_pressing_b_after_the_loop_until_the_lock_reads_zero():
    from pipeline.rom.discover import step_dialogue
    c, out = LateCloseClient(), _found()
    assert step_dialogue(c, lambda q: "", out) is False      # no candidate: never read 0 while it looked
    assert "sLockFieldControls" in out.pending
    assert c.iw[LOCK - IWRAM[0]] == 0 and c.phase == "idle"
    assert [k for k, _ in c.presses].count("B") == 10
    assert [p for p in c.presses if p[0] == "A" and p[1] == "menu"] == []


class SecondMessageClient(PcClient):
    """Vanilla Emerald: the A after "booted up the PC" prints "What would you like to do?" for ~60 frames, then the
    menu opens. Each printing frame writes a fresh EWRAM byte (a glyph)."""

    GLYPHS_AT = 0x30000

    def __init__(self):
        self.left, self.drawn = 0, 0
        super().__init__()

    def _sync(self):
        if self.phase == "printing":
            self.phase = "msg"
            super()._sync()
            self.phase = "printing"
            self.ew[MENU - EWRAM[0] + 2] = 0xFF          # no menu yet: its cursor byte is stale
        else:
            super()._sync()

    def press(self, seq):
        k = seq[0].keys[0]
        if k == "A" and self.phase == "msg":
            self.presses.append((k, self.phase))
            self.phase, self.left = "printing", 60
            return self._sync()
        if self.phase == "printing":
            self.presses.append((k, self.phase))          # ignored while it prints
            return None
        return super().press(seq)

    def advance(self, n):
        if self.phase == "printing":
            for _ in range(n):
                self.ew[self.GLYPHS_AT + self.drawn] = 1
                self.drawn += 1
            self.left -= n
            if self.left <= 0:
                self.phase = "menu"
            self._sync()


def test_step_dialogue_waits_for_the_second_message_before_the_menu_keys():
    """Live D-554: the menu opens only once "What would you like to do?" has printed; Down/Up before it found no cursor."""
    from pipeline.rom.discover import step_dialogue
    c, out = SecondMessageClient(), _found()
    assert step_dialogue(c, lambda q: "", out), out.pending
    assert out.symbols["sMenu"].addr == MENU
    assert not [p for p in c.presses if p[0] in ("Down", "Up") and p[1] != "menu"]


def test_wait_printed_cost_on_a_full_ewram():           # informational: prints the timing with -s
    import time
    from pipeline.rom.discover.dialogue import PRINT_POLLS, _wait_printed
    c = PrintClient(new_polls=10_000)
    t = time.perf_counter(); _wait_printed(c); worst = time.perf_counter() - t
    c = PrintClient(new_polls=2)
    t = time.perf_counter(); _wait_printed(c); typical = time.perf_counter() - t
    print(f"\n_wait_printed 256 KiB: worst {worst * 1000:.0f} ms ({PRINT_POLLS} polls), short {typical * 1000:.0f} ms")
    assert worst < 5


def test_advance_on_the_pick_who_fights_screen_names_choose_party():
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="unknown", screen="choose_party", map_group=0, map_num=0, x=0, y=0)
    r = ex(sim).advance_dialog()
    assert r["status"] == "interrupted" and "choose_party(slots)" in r["hint"] and sim.presses == [], r


@pytest.mark.parametrize("tool", ["interact", "advance_dialog"])
@pytest.mark.parametrize("polls, reason", [(7, "battle"), (60, "battle"), (61, "script_lock")])
def test_a_press_with_no_text_waits_for_the_battle_it_starts(tool, polls, reason):
    """A static Pokémon that only cries: a lock without text, our A, then the battle's intro reads unknown."""
    sim = Sim([])
    modes = iter(["overworld", "dialogue"] if tool == "interact" else ["dialogue"])     # interact presses on the field

    def read(c, p):
        sim.polls = getattr(sim, "polls", 0)
        mode = next(modes, None)
        if mode is None:
            sim.polls += 1
            mode = "unknown" if sim.polls <= polls else "battle"
        return GameState(frame=0, mode=mode, map_group=0, map_num=0, x=0, y=0)
    sim.read = read
    r = getattr(ex(sim), tool)()
    assert r["reason"] == reason and sim.presses == ["A"], r


@pytest.mark.parametrize("polls, reason", [(6, "battle"), (7, "script_lock")])
def test_advance_without_a_press_still_stops_after_six_unknown_polls(polls, reason):
    sim = Sim([])
    seen = {"n": 0}

    def read(c, p):
        seen["n"] += 1
        return GameState(frame=0, mode="unknown" if seen["n"] <= polls else "battle", map_group=0, map_num=0, x=0, y=0)
    sim.read = read
    r = ex(sim).advance_dialog()
    assert r["reason"] == reason and sim.presses == [], r


@pytest.mark.parametrize("after,moved", [((0, 1, 0), [1, 0]), ((0, 0, 0), None), ((7, 3, 4), None)])
def test_interact_says_when_the_games_script_moved_the_player(after, moved):
    """The A press opens a dialogue; its script then leaves him on the same map elsewhere (said), where he stood or on
    another map (a warp: not said)."""
    sim = Sim([])

    def read(c, p):
        a = sim.presses.count("A")
        num, x, y = after if a >= 2 else (0, 0, 0)
        return GameState(frame=0, mode="dialogue" if a == 1 else "overworld", map_group=0, map_num=num,
                         x=x, y=y, facing="up", text="Hi")
    sim.read = read
    r = ex(sim).interact("up")
    assert r["status"] == "done" and sim.presses == ["A", "A"]
    if moved is None:
        assert "moved" not in r
    else:
        assert (r["moved"]["from"], r["moved"]["to"]) == ([0, 0], moved) and "script" in r["moved"]["why"]
