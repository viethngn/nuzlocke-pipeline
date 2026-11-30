"""`title` discovery: the title screen's and main menu's callback2, read while the user holds each screen. Presses nothing."""
import struct

from pipeline.rom.discover.core import Found
from pipeline.rom.discover.title import step_title
from pipeline.rom.profile import Symbol

GMAIN, OW, TITLE, MENU = 0x030022C0, 0x08085A91, 0x08104311, 0x08106551


class Client:
    """callback2 reads `screens[k]` (a value or a per-read list) after the user's k-th Enter; any press fails the test."""
    def __init__(self, *screens):
        self.screens, self.k, self.i = screens, -1, 0

    def ask(self, q):
        self.k, self.i = self.k + 1, 0
        return ""

    def batch(self, cmds):
        out = []
        for name, args in cmds:
            assert name in ("read_ranges", "advance"), name
            if name == "read_ranges":
                v = self.screens[self.k]
                v = v[min(self.i, len(v) - 1)] if isinstance(v, list) else v
                self.i += 1
                out.append([struct.pack("<I", v).hex()])
            else:
                out.append({})
        return out

    def press(self, *a, **k):
        raise AssertionError("pressed a key")


def found():
    f = Found()
    f.symbols["gMain"] = Symbol(GMAIN, 8, ["t"])
    f.mode_signatures["overworld"] = OW
    return f


def test_records_both_screens_when_each_read_is_stable_and_new():
    f, c = found(), Client(TITLE, MENU)
    assert step_title(c, c.ask, f)
    assert (f.mode_signatures["title"], f.mode_signatures["main_menu"]) == (TITLE, MENU)
    assert "title" not in f.pending and f.mechanics["title"]["evidence"]


def test_a_flickering_read_records_nothing_for_that_screen():
    f, c = found(), Client([TITLE] * 30 + [TITLE + 2] + [TITLE] * 29, [MENU, MENU + 2] * 30)
    assert not step_title(c, c.ask, f)
    assert "title" not in f.mode_signatures and "main_menu" not in f.mode_signatures
    assert "not stable" in f.pending["title"]


def test_a_value_known_as_another_screen_is_not_recorded():
    f, c = found(), Client(OW, MENU)
    assert step_title(c, c.ask, f)
    assert "title" not in f.mode_signatures and f.mode_signatures["main_menu"] == MENU
    assert "overworld" in f.pending["title"]


def test_one_value_for_both_screens_is_recorded_once_as_title():
    f, c = found(), Client(TITLE, TITLE)
    assert step_title(c, c.ask, f)
    assert f.mode_signatures["title"] == TITLE and "main_menu" not in f.mode_signatures


def test_without_gmain_it_reads_nothing():
    f = Found()
    assert not step_title(Client(), lambda q: "", f) and "needs" in f.pending["title"]


def test_it_runs_only_through_only_and_is_never_a_pressing_step():
    from pipeline.rom.discover.core import ALL_STEPS, EXTRA_STEPS, PRESSING_STEPS
    from pipeline.rom.discover.runner import run_discovery
    assert "title" in EXTRA_STEPS and "title" not in ALL_STEPS and "title" not in PRESSING_STEPS
    f, c = found(), Client(TITLE, MENU)
    run_discovery(c, c.ask, "expansion", f, only={"title"})
    assert f.mode_signatures["main_menu"] == MENU
