"""Independent checks of D-343 (field_learn_move at a move relearner): the forget cursor, the bounded waits, stale text."""
from types import SimpleNamespace as NS

import pytest

import pipeline.battle.learn as learn_mod
import pipeline.exec.items as items_mod
from pipeline.exec.menus import MenuDriver
from tests.test_actor_learn import Ewram
from tests.test_field_learn_move import Ex, RelearnDrv


class CursorRelearn(RelearnDrv):
    """RelearnDrv with a real EWRAM cursor byte: Up/Down on the forget screen move it (real calibrate_cursor and
    move_cursor run); the A on the forget screen replaces the move in the row the cursor is on."""

    def __init__(self, ex, st, start=0, twin=None):
        super().__init__(ex, st)
        self.e = Ewram(twin=twin, cur=start)
        self.at_a = []
        self.c = NS(read=lambda a, n: self.e.read_many([(a, n)])[0], read_many=self.e.read_many,
                    advance=lambda n: (self.e.advance(n), self._adv(n)))
        self.move_cursor = MenuDriver.move_cursor.__get__(self)

    def _addr(self, n):
        return n if isinstance(n, int) else 0x02000200       # sMenu: reads 0 (the YES/NO cursor on YES)

    def tap(self, k, n):
        if self.st == "forget" and k in ("Up", "Down"):
            self.presses += 1
            self.log.append(k)
            self.e.tap(k)
            return
        if self.st == "forget":
            row = self.e.m[Ewram.CUR]
            self.at_a.append(row)
            self.ex.party[0].moves = [9 if i == row else i + 1 for i in range(4)]
            self.presses += 1
            self.log.append(k)
            self.st, self.t = "fade", 0
            return
        super().tap(k, n)


@pytest.fixture(autouse=True)
def _calibrated(monkeypatch):
    monkeypatch.setattr(items_mod, "calibrate_cursor", lambda c, tap, start=None: ([0], ""))


@pytest.fixture
def real_cursor(monkeypatch):
    monkeypatch.setattr(items_mod, "calibrate_cursor", learn_mod.calibrate_cursor)


@pytest.mark.parametrize("start", [0, 2])
@pytest.mark.parametrize("st", ["question", "which"])
@pytest.mark.parametrize("forget", [0, 1, 2, 3])
def test_relearner_forget_a_lands_on_the_chosen_row(real_cursor, forget, st, start):
    """The A on the forget screen is pressed with the cursor on `forget`, and only that move is replaced."""
    ex = Ex([])
    ex._menus_cache = d = CursorRelearn(ex, st, start)
    r = ex.field_learn_move(forget)
    assert d.at_a == [forget], (r, d.log)
    assert r["status"] == "done" and r["reason"] == "replaced", r
    ev = r["new_events"][0]
    assert ev["type"] == "move_learned" and ev["move"] == 9 and ev["forgot"] == forget + 1, ev
    assert ex.party[0].moves == [9 if i == forget else i + 1 for i in range(4)]


@pytest.mark.parametrize("forget", [0, 3])
def test_relearner_forget_with_a_twin_byte_that_sticks_presses_no_wrong_a(real_cursor, forget):
    """A second byte that tracks the cursor then sticks (live: tides-05): never an A on another row."""
    ex = Ex([])
    ex._menus_cache = d = CursorRelearn(ex, "which", twin=0)
    orig = d.e.tap
    d.e.tap = lambda k: (orig(k), d.e.m.__setitem__(0x100, min(d.e.m[Ewram.CUR], 2)))
    r = ex.field_learn_move(forget)
    assert d.at_a in ([forget], []), (r, d.log)


class NeverClears(RelearnDrv):
    """After the forget A the relearner's fade back keeps showing "which move..." forever on screen "other"."""

    def tap(self, k, n):
        if self.st == "forget":
            self.presses += 1
            self.log.append(k)
            self.ex.party[0].moves = [1, 2, 3, 9]
            self.st = "fade"
            return
        super().tap(k, n)

    def _adv(self, n):
        self.t += n

    def message(self):
        return "which move should be forgotten?" if self.st == "fade" else super().message()


def test_a_stuck_stale_forget_text_ends_bounded_with_no_further_a():
    ex = Ex([])
    ex._menus_cache = d = NeverClears(ex, "which")
    r = ex.field_learn_move(3)
    assert r["reason"] == "unexpected_text", r
    assert d.log == ["A", "A"], d.log               # the "which" A, then the forget A: nothing into whatever follows


class IntoScript(RelearnDrv):
    """The relearner closes at once: the field's script line is up at the first poll after the forget A."""

    def tap(self, k, n):
        if self.st == "forget":
            self.presses += 1
            self.log.append(k)
            self.ex.party[0].moves = [1, 2, 3, 9]
            self.st = "field"
            return
        super().tap(k, n)


def test_the_script_line_after_the_relearner_gets_no_forget_loop_a():
    ex = Ex([])
    ex._menus_cache = d = IntoScript(ex, "which")
    ex.field_learn_move(3)
    assert d.log[:2] == ["A", "A"]
    assert "A" not in d.log[2:], d.log              # _scenes' only key on a dialogue is B


@pytest.mark.parametrize("screen", ["party_menu", "other"])
def test_stale_question_text_on_an_unrelated_screen_is_taken_as_the_question(screen):
    """Documented residual (D-343 'cost if wrong'): an explicit learn_move call on a party_menu/'other' screen whose
    gStringVar4 still holds 'make room for' presses A and ends in a menu error; nothing presses by itself."""
    ex = Ex([])
    d = ex._menus_cache = RelearnDrv(ex)
    d.screen = lambda: screen
    d._snap = lambda: NS(cb2=5, window_open=False, menu={"min": 0, "max": 1}, window_height=2)
    d.back_to_overworld = lambda: True
    r = ex.field_learn_move(1)
    assert d.log.count("A") >= 1, (r, d.log)


def test_stale_text_on_the_overworld_or_dialogue_presses_nothing():
    for screen in ("overworld", "dialogue", "field_bag", "bag", "start_menu"):
        ex = Ex([])
        d = ex._menus_cache = RelearnDrv(ex)
        d.screen = lambda s=screen: s
        r = ex.field_learn_move(1)
        assert r["reason"] == "not_my_turn" and d.log == [], (screen, r)


def test_no_at_the_party_menus_which_page_presses_b_then_backs_out():
    """Reachable since D-343 (before: not_my_turn, nothing pressed): forget=None on the party menu's 'Which move
    should be forgotten?' page. B is pressed; if no 'Stop trying to teach' follows, it ends interrupted/menu_desync
    after back_to_overworld's B presses (the party menu's page is not the relearner's: it does not wait for an A)."""
    ex = Ex([])
    d = ex._menus_cache = RelearnDrv(ex, "which")
    d.screen = lambda: "party_menu"
    d.tap = lambda k, n: (d.log.append(k), setattr(d, "presses", d.presses + 1))
    d.back_to_overworld = lambda: True
    r = ex.field_learn_move(None)
    assert d.log == ["B"] and (r["status"], r["reason"]) == ("interrupted", "menu_desync"), (r, d.log)
