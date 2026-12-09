"""fish and rod / water find_encounter against a scripted cast."""
from types import SimpleNamespace as NS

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
