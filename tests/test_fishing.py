"""fish and rod / water find_encounter against a scripted cast."""
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.fishing import FishingMixin, rod_key
from pipeline.exec.field import FieldMixin
from pipeline.exec.menus import MenuError
from pipeline.rom.profile import Profile, Symbol
from pipeline.state.reader import GameState
from pipeline.world import behaviors as B
from tests.test_field import make_world

ROD = {"id": 262, "name": "Old Rod", "pocket": "Key Items"}


class Menus:
    def __init__(self, sim):
        self.sim, self.presses = sim, 0

    def check(self):
        if self.sim.undiscovered:
            raise MenuError("not_discovered", "needs field menus")

    def message(self):
        return self.sim.message()

    def screen(self):
        return "overworld" if self.sim.msg_text() == "" else "dialogue"

    def back_to_overworld(self):
        return True


class Cast(FishingMixin, FieldMixin):
    """A scripted cast: `script(frame, a_frames)` -> (text, battle?)."""

    def __init__(self, script=None, facing="up", water=((3, 2),), rods=("Old Rod",), key_items="ok",
                 surfing=False, unconfirmed=False):
        self.f, self.a_frames, self.script, self.used = 0, [], script, False
        self.t0 = None
        self.undiscovered = False
        self.key_items, self.rods = key_items, rods
        self.world = make_world({xy: B.MB_OCEAN_WATER for xy in water})
        self.s = GameState(frame=0, mode="overworld", map_group=0, map_num=1, x=3, y=3, facing=facing)
        self.surfing = surfing
        self.menus_obj = Menus(self)
        self.taps = []
        self.client = NS(advance=self._advance, press=lambda seq: None)
        lay = {"PlayerAvatar": {"flags_off": 0, "surf_bit": 8, "surf_bit_confirmed": not unconfirmed},
               "Bag": {"pockets": {"Key Items": {"index": 4, "named_by": "contents"}}}}
        self.profile = Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols={}, mode_signatures={},
                               layouts=lay)

    @property
    def menus(self):
        return self.menus_obj

    @property
    def world_cache(self):
        return NS(get=lambda c, p, r, s: self.world)

    rom = None

    def _advance(self, n):
        self.f += n

    def _state(self):
        import copy
        s = copy.deepcopy(self.s)
        if self.t0 is not None and self.script:
            _, battle = self.script(self.f - self.t0, [x - self.t0 for x in self.a_frames])
            s.mode = "battle" if battle else "overworld"
        return s

    def msg_text(self):
        if self.t0 is None or not self.script:
            return ""
        return self.script(self.f - self.t0, [x - self.t0 for x in self.a_frames])[0]

    def message(self):
        return self.msg_text().lower()

    def _tap(self, key, hold, release):
        self.taps.append(key)
        if key == "A":
            self.a_frames.append(self.f)
        else:                                            # turning toward adjacent water
            self.s.facing = key.lower()
        self.f += hold + release

    def _is_surfing(self, s):
        return self.surfing

    def _read_bag(self):
        return {"Key Items": self.key_items if self.key_items != "ok" else
                [{"id": 1, "name": n, "qty": 1} for n in self.rods]}

    def _find_item(self, name):
        return ({**ROD, "name": name}, [])

    def _open_item_menu(self, d, rec, name, what):
        self.used = True
        self.t0 = self.f


def bite_then_battle(t, a):
    if t < 30:
        return "", False
    if t < 60:
        return "Oh! A bite!", False
    if any(30 <= x <= 36 for x in a):             # A inside the window
        return ("Landed a POKéMON!", False) if t < 80 else ("", True)
    return "It got away...", False


def nibble(t, a):
    return ("", False) if t < 40 else ("Not even a nibble...", False) if not any(x > 40 for x in a) else ("", False)


def got_away(t, a):
    if t < 30:
        return "", False
    return ("Oh! A bite!", False) if t < 31 else ("It got away...", False) if not any(x > 31 and x < 40 for x in a) else ("", False)


def rounds(n, window=30):
    """Expansion's GEN_3 cast with n bite rounds: dots, "Oh! A bite!" (A within `window` frames), and after each answered
    bite the bite text stays ~20 frames, then dots again. Any A outside a bite window cancels: "It got away..."."""
    def script(t, a):
        start, lo = 30, 0                                    # bite round r shows from `start`; A's before it cancel
        for r in range(n):
            if (bad := [x for x in a if lo <= x < start]):
                end = bad[0]
                return ("", False) if any(x > end for x in a) else ("It got away...", False) if t >= end else \
                    ("Oh! A bite!" if r and t < lo + 20 else "··", False)
            if t < start:
                return ("Oh! A bite!" if r and t < lo + 20 else "···", False)
            ans = next((x for x in a if start <= x < start + window), None)
            if ans is None:
                return ("Oh! A bite!", False) if t < start + window else \
                    ("", False) if any(x >= start + window for x in a) else ("It got away...", False)
            lo, start = ans + 1, ans + 40
        if t < lo + 20:
            return ("Oh! A bite!" if t < lo + 5 else "A POKéMON's on the hook!", False)
        return "", True
    return script


def test_super_rod_three_bite_rounds_get_one_a_each_and_end_in_battle():
    c = Cast(rounds(3), rods=("Super Rod",))
    r = c.fish("super_rod")
    assert r["status"] == "done" and r["reason"] == "battle", r
    bites = [t - c.t0 for t in c.a_frames]
    assert len(bites) >= 3                                         # one per bite (+ A's on the hooked text only)
    msgs = [rounds(3)(x, [y - c.t0 for y in c.a_frames if y < x])[0] for x in bites]
    assert msgs[:3] == ["Oh! A bite!"] * 3 and all("hook" in m for m in msgs[3:])   # none in the dots, never 2 per bite


def test_one_round_cast_unchanged_and_no_bite_presses_nothing():
    c = Cast(rounds(1))
    assert c.fish("old_rod")["reason"] == "battle" and c.a_frames and 30 <= c.a_frames[0] - c.t0 < 60
    n = Cast(lambda t, a: ("···", False) if t < 40 else ("Not even a nibble...", False) if not a else ("", False))
    r = n.fish("old_rod")
    assert r["reason"] == "no_bite" and r["cast"] == "no_nibble" and r["bite"] is False and n.taps == ["A"]   # A only on the end text


def test_bite_then_battle_reports_the_rod_as_method():
    c = Cast(bite_then_battle)
    r = c.fish("old_rod")
    assert r["status"] == "done" and r["reason"] == "battle" and r["method"] == "old_rod"
    assert c.used and c.taps == ["A"]                       # A once, inside the bite window; never in the dots
    assert 30 <= c.a_frames[0] - c.t0 <= 36


def test_no_nibble_ends_done_no_bite():
    c = Cast(nibble)
    r = c.fish("old_rod")
    assert r["status"] == "done" and r["reason"] == "no_bite" and r["cast"] == "no_nibble"


def test_it_got_away_ends_done_no_bite():
    c = Cast(lambda t, a: ("", False) if t < 30 else ("It got away...", False) if not a else ("", False))
    r = c.fish("old_rod")
    assert r["reason"] == "no_bite" and r["cast"] == "got_away" and c.taps == ["A"]      # A only advances that text


def test_turns_to_adjacent_water_and_refuses_without_any():
    c = Cast(bite_then_battle, facing="left", water=((3, 2),))      # water above, facing left
    assert c.fish("old_rod")["reason"] == "battle" and c.taps[0] == "Up"
    dry = Cast(bite_then_battle, water=())
    r = dry.fish("old_rod")
    assert r["reason"] == "no_water" and not dry.used and dry.taps == []


def test_no_rod_and_key_items_pocket_not_discovered():
    c = Cast(bite_then_battle, rods=("Bicycle",))
    r = c.fish("old_rod")
    assert r["reason"] == "no_rod" and not c.used
    c2 = Cast(bite_then_battle, key_items="not_discovered")
    r2 = c2.fish("rod")
    assert r2["reason"] == "not_discovered" and "Key Items" in r2["hint"] and not c2.used
    c3 = Cast(bite_then_battle, rods=("Good Rod",))
    assert c3.fish("old_rod")["reason"] == "no_rod"                 # a specific rod is not swapped for another
    assert c3.fish("rod")["method"] == "good_rod"                  # the best one you carry


def test_unverified_pocket_is_noted_and_surfing_refused():
    c = Cast(bite_then_battle)
    c.profile.layouts["Bag"]["pockets"]["Key Items"]["named_by"] = "enum order"
    assert c.fish("old_rod")["pocket_unverified"] is True
    assert Cast(bite_then_battle, surfing=True).fish("old_rod")["reason"] == "surfing"
    assert Cast(bite_then_battle).fish("pole")["reason"] == "bad_rod"


def test_find_encounter_rod_loops_casts_until_battle():
    scripts = [nibble, nibble, bite_then_battle]
    c = Cast()
    state = {"n": 0}

    def reset_cast(d, rec, name, what):
        c.script = scripts[state["n"]]
        state["n"] += 1
        c.a_frames, c.t0 = [], c.f
    c._open_item_menu = lambda d, rec, name, what: reset_cast(d, rec, name, what)
    r = c.find_encounter("old_rod", max_casts=5)
    assert r["reason"] == "battle" and r["casts"] == 3 and r["method"] == "old_rod"
    c2 = Cast()
    c2._open_item_menu = lambda d, rec, name, what: (setattr(c2, "script", nibble), setattr(c2, "a_frames", []),
                                                      setattr(c2, "t0", c2.f))
    r2 = c2.find_encounter("old_rod", max_casts=2)
    assert r2["reason"] == "max_casts" and r2["casts"] == 2


def test_water_refused_while_the_surf_bit_is_unconfirmed_and_reads_not_surfing():
    c = Cast(surfing=False, unconfirmed=True)
    c.profile.symbols["gPlayerAvatar"] = Symbol(0x0200588C, 8, ["t"])
    r = c.find_encounter("water")
    assert r["status"] == "failed" and r["reason"] == "not_discovered" and "prior" in r["hint"]
    assert Cast(surfing=False).find_encounter("water")["reason"] in ("not_surfing", "not_discovered")


def test_rod_key_names():
    assert [rod_key(x) for x in ("Old Rod", "good", "super_rod", "rod", "x")] == ["old_rod", "good_rod", "super_rod", "rod", None]


def test_the_cast_text_is_the_string_of_the_printer_that_moved_last():
    """Fishing prints ROM strings through the text printers: only pointers that changed since the cast began count."""
    import struct
    from types import SimpleNamespace as NS

    from pipeline.exec.fishing import FishingMixin, PRINTER_SIZE, PRINTERS
    from pipeline.rom.charmap import encode_text
    from pipeline.world.rom_image import ROM_BASE, RomImage

    rom = bytearray(0x400)
    rom[0xFF] = rom[0x11F] = 0xFF                                    # the previous strings' terminators
    rom[0x100:0x100 + 20] = encode_text("Oh! A bite!")
    rom[0x120:0x120 + 30] = encode_text("Not even a nibble...")
    img = RomImage.from_bytes(bytes(rom))
    ram = bytearray(PRINTERS * PRINTER_SIZE)

    class C:
        def read(self, a, n):
            return bytes(ram[a - 0x1000:a - 0x1000 + n])

    f = FishingMixin()
    f.client, f.rom = C(), img
    f.profile = NS(symbols={"gTextPrinters": NS(addr=0x1000)})
    struct.pack_into("<I", ram, 0, ROM_BASE + 0x125)                # the previous cast's text is still in printer 0
    f._cast_reset()
    assert f._cast_text(None) == ""                                 # stale: nothing has changed yet
    struct.pack_into("<I", ram, PRINTER_SIZE * 3, ROM_BASE + 0x104)  # a new string in printer 3
    assert "bite" in f._cast_text(None)
    struct.pack_into("<I", ram, PRINTER_SIZE * 3, 0x02021000)       # the dots: a RAM string, so the bite text is gone
    assert f._cast_text(None) == ""
    struct.pack_into("<I", ram, PRINTER_SIZE * 3, ROM_BASE + 0x105)  # the next bite: shown afresh
    assert "bite" in f._cast_text(None)
    struct.pack_into("<I", ram, 0, ROM_BASE + 0x12F)
    assert "nibble" in f._cast_text(None)


# -- a bite the text reader missed (live notes 622/629): "Oh! A bite!" stayed on screen, A still answered it
class Unreadable(Cast):
    """The screen shows the bite text (so the dialogue is open) but `_cast_text` never reads it."""

    def _cast_text(self, d):
        return ""


def late_bite(t, a):
    """The bite text sits on the screen; the battle starts once A is pressed (however late)."""
    return ("Oh! A bite!", any(x >= 30 for x in a))


def test_an_unread_bite_is_answered_with_one_a_after_the_window_and_the_battle_is_a_bite():
    from pipeline.exec.fishing import CAST_FRAMES

    c = Unreadable(late_bite)
    r = c.fish("old_rod")
    assert (r["status"], r["reason"]) == ("done", "battle"), r
    assert r["bite"] is True and r["method"] == "old_rod"
    assert c.taps == ["A"] and c.a_frames[0] - c.t0 >= CAST_FRAMES      # the full window first, then one press


def test_no_extra_a_when_the_controls_are_free_after_the_window():
    """Nothing on screen (the overworld is free): an A facing the water would open the Surf question, so none is pressed."""
    c = Unreadable(lambda t, a: ("", False))
    r = c.fish("old_rod")
    assert r["reason"] == "timeout" and c.taps == [], r


def test_an_unread_bite_whose_answer_shows_the_on_the_hook_text_gets_a_second_a_for_the_battle():
    """This ROM: the A on "Oh! A bite!" leads to "A POKéMON's on the hook!", which also waits for A."""
    def script(t, a):
        n = len(a)
        return ("Oh! A bite!", False) if n == 0 else ("A POKéMON's on the hook!", False) if n == 1 else ("", True)

    c = Unreadable(script)
    r = c.fish("old_rod")
    assert (r["status"], r["reason"]) == ("done", "battle"), r
    assert r["bite"] is True and c.taps == ["A", "A"], c.taps


def test_no_further_a_when_the_controls_come_free_after_the_answering_a():
    c = Unreadable(lambda t, a: ("Oh! A bite!", False) if not a else ("", False))
    r = c.fish("old_rod")
    assert r["reason"] == "timeout" and c.taps == ["A"], r


# -- expansion 1.15.2: a linked list of text printers (sFirstTextPrinter), the bite read from the fishing task's step
HOOK, NIBBLE, AWAY = "A POKéMON's on the hook!", "Not even a nibble…", "It got away…"
HEAD, TASKS, NODE, NEXT = 0x02001000, 0x03006140, 0x02020000, 0x2C
TASK_FN, OTHER_FN = 0x08151B69, 0x08100001


def _texts_rom():
    """(ROM, {text: address}). As on Heart & Soul, "It got away" follows 80 bytes of other data with no 0xFF before it."""
    from pipeline.rom.charmap import encode_text
    from pipeline.world.rom_image import ROM_BASE, RomImage
    rom, at = bytearray(b"\xff" * 0x10 + b"\x08" * 80), {}
    for t in (AWAY, NIBBLE, HOOK):
        at[t] = ROM_BASE + len(rom)
        rom += encode_text(t)
    return RomImage.from_bytes(bytes(rom) + bytes(0x100)), at


ROM_IMG, AT = _texts_rom()


class Listed(Cast):
    """A cast seen only through RAM: the end texts have a live printer, the bite only the task's step. gTasks also holds
    another active task whose data reads as a bite step, and a dead slot with the last cast's Task_Fishing."""

    def __init__(self, script=None, stale=0, per_read=0, **kw):
        super().__init__(script, **kw)
        self.rom, self.stale, self.per_read = ROM_IMG, stale, per_read      # stale: polls an older printer outlives USE
        self.client.read = self._read
        self.menus_obj.message = lambda: "gstringvar4 is never the source here"
        self.profile.symbols.update(sFirstTextPrinter=Symbol(HEAD, 4, ["t"]), gTasks=Symbol(TASKS, 640, ["t"]))
        self.profile.layouts.update(TextPrinter={"current_char": 0, "next": NEXT}, Fishing={
            "task_func": TASK_FN, "task_size": 40, "tasks": 16, "active": 4, "step": 8, "bite_steps": [8, 9]})

    def _read(self, addr, n):
        import struct
        text = self.msg_text()
        ptrs = [AT[AWAY] + 3] * (self.t0 is None or self.f - self.t0 < self.stale) + [AT[t] + 5 for t in AT if t == text]
        self.f += self.per_read                                             # live, the game runs on between two reads
        if addr == HEAD:
            return struct.pack("<I", NODE if ptrs else 0)
        if addr == TASKS:
            step = 8 if "bite" in text else 4
            return b"".join(struct.pack("<IBBBBH30x", *t) for t in (
                (OTHER_FN, 1, 0, 0, 0, 8), (TASK_FN, 0, 0, 0, 0, 8), (TASK_FN, bool(text), 0, 0, 0, step))) + bytes(13 * 40)
        i = (addr - NODE) // 0x30
        if i >= len(ptrs):                                                  # freed between the two reads
            return bytes(n)
        return struct.pack("<I40xI", ptrs[i], NODE + 0x30 * (i + 1) if i + 1 < len(ptrs) else 0)


def task_cast(*dots, prompt=True, first=62):
    """fishing.c's cast: ``first`` frames, then per round its dots (an A cancels) and 30 frames of "Oh! A bite!" for A,
    then the hook text until A. ``prompt=False``: Heart & Soul's default option, dots that ignore A, then the hook."""
    def script(t, a):
        def end(at):
            return ("", False) if any(at < x < t for x in a) else (AWAY, False)
        lo = first
        for d in dots if prompt else ():
            bite = lo + d
            if (bad := [x for x in a if lo <= x < bite]):
                return end(bad[0])
            ans = next((x for x in a if bite <= x < bite + 30), None)
            if ans is None and t >= bite + 30:
                return end(bite + 30)
            if t < bite or ans is None or t <= ans:
                return ("···" if t < bite else "Oh! A bite!", False)
            lo = ans + 1
        lo += 0 if prompt else sum(dots)
        if t < lo:
            return "···", False
        return ("", True) if any(lo <= x < t for x in a) else (HOOK, False)
    return script


def test_listed_printers_every_bite_round_gets_one_a_then_the_hook_text_one():
    for per_read in (0, 1):
        c = Listed(task_cast(80, 40, 60), stale=5, per_read=per_read, rods=("Super Rod",))
        r = c.fish("super_rod")
        assert (r["status"], r["reason"], r["bite"]) == ("done", "battle", True), r
        assert c.taps == ["A"] * 4                                          # none for the stale "It got away"


def test_listed_printers_a_cast_without_a_bite_prompt_goes_from_the_dots_to_the_hook():
    c = Listed(task_cast(100, prompt=False))
    r = c.fish("old_rod")
    assert r["reason"] == "battle" and c.taps == ["A"] and c.a_frames[0] - c.t0 >= 162, r


def test_listed_printers_end_texts_are_told_apart_and_hinted_without_the_data_before_them():
    for text, why in ((NIBBLE, "no_nibble"), (AWAY, "got_away")):
        c = Listed(lambda t, a: ("···", False) if t < 40 else (text, False) if not a else ("", False))
        r = c.fish("old_rod")
        assert (r["reason"], r["cast"], r["bite"]) == ("no_bite", why, False) and c.taps == ["A"], r
        assert r["hint"] == text.lower()


class Printers(FishingMixin):
    """The reader alone, over a hand-made list: ``ptrs`` alive now, or ``mem`` raw words by address."""

    def __init__(self, *ptrs):
        c = Listed()
        self.profile, self.rom, self.client, self.ptrs, self.mem, self.reads = c.profile, ROM_IMG, self, ptrs, None, 0

    def read(self, addr, n):
        import struct
        self.reads += 1
        mem = self.mem or {HEAD: NODE if self.ptrs else 0, **{
            NODE + 0x30 * i + k: v for i, p in enumerate(self.ptrs)
            for k, v in ((0, p), (NEXT, NODE + 0x30 * (i + 1) if i + 1 < len(self.ptrs) else 0))}}
        return b"".join(struct.pack("<I", mem.get(addr + k, 0)) for k in range(0, n, 4))


def test_a_freed_printer_neither_loses_nor_repeats_a_message():
    p, seen = Printers(AT[AWAY]), []
    p._cast_reset()                                                         # a printer from before the cast
    for ptrs in ((AT[AWAY],), (AT[AWAY], AT[HOOK]), (AT[HOOK] + 1,), (), (), (AT[NIBBLE],), (AT[NIBBLE],), ()):
        p.ptrs = ptrs
        seen.append(p._cast_text(None))
    hook, nibble = HOOK.lower(), NIBBLE.lower()
    assert seen == ["", hook, hook, "", "", nibble, nibble, ""]


def test_a_looped_or_garbage_printer_list_ends():
    p = Printers()
    p.mem = {HEAD: NODE, NODE: AT[HOOK], NODE + NEXT: NODE}
    assert p._printer_ptrs() == (AT[HOOK],) * 32 and p.reads == 33
    for bad in (0xFFFFFFFF, NODE + 2, 0x08000000, 0x02040000 - 4):
        p.mem, p.reads = {HEAD: bad}, 0
        assert p._printer_ptrs() == (0,) * 32 and p.reads == 1


def test_an_engine_with_gTextPrinters_never_reads_the_list_or_the_task():
    p = Printers()
    p.profile.symbols["gTextPrinters"] = Symbol(0x02005000, 0x480, ["t"])
    p.mem = {HEAD: NODE, NODE: AT[HOOK], TASKS: TASK_FN, TASKS + 4: 1, TASKS + 8: 8}
    p._cast_reset()
    assert p._cast_text(None) == "" and p.reads == 2                        # one array read each
    p.mem[0x02005000 + 0x24] = AT[NIBBLE]
    assert p._cast_text(None) == NIBBLE.lower()


@pytest.mark.xfail(strict=True, reason="FINDING: CAST_FRAMES (900) is shorter than a long Super Rod cast (6 rounds, up to "
                                       "about 1390 frames); the A presses after it cancel the cast in its dots")
def test_a_six_round_super_rod_cast_longer_than_the_window_is_not_cancelled():
    c = Cast(task_cast(*[160] * 6), rods=("Super Rod",))
    r = c.fish("super_rod")
    assert r["reason"] == "battle", (r, [x - c.t0 for x in c.a_frames])
