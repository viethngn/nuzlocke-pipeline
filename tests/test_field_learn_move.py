"""field_learn_move after the forget press: credits the Pokémon that learned, presses A only on the learn texts."""
from types import SimpleNamespace as NS

from pipeline.exec.items import ItemsMixin


class Drv:
    """Cursor on the forget screen already; after the forget A the screen shows `texts` one by one, then the overworld."""

    def __init__(self, ex, texts):
        self.ex, self.texts, self.presses, self.log = ex, list(texts), 0, []
        self.c = NS(read=lambda a, n: bytes([0]), advance=lambda n: None)

    def _snap(self):
        return NS(cb2=1)

    def _addr(self, n):
        return 0

    def move_cursor(self, *a):
        pass

    def tap(self, k, n):
        self.presses += 1
        self.log.append(k)
        if len(self.log) > 1:
            self.texts.pop(0)
        if not self.texts:
            self.ex.party[1].moves = [9, 2, 3, 4]       # slot 2 learned move 9, forgot 1

    def screen(self):
        return "overworld" if not self.texts else "other"

    def message(self):
        return self.texts[0] if self.texts else ""

    def back_to_overworld(self):
        return True

    def wait(self, pred, polls=1):
        return pred()


class Ex(ItemsMixin):
    def __init__(self, texts):
        self.party = [NS(personality=11, moves=[1, 2, 3, 4]), NS(personality=22, moves=[1, 2, 3, 4])]
        self.profile = NS(mode_signatures={"move_forget": 1}, symbols={"gMoveForgetCursor": 1})
        self._menus_cache = Drv(self, texts)

    def _state(self):
        return NS(party=self.party, summary=lambda: {})


def test_non_lead_learner_is_credited():
    ex = Ex(["1, 2 and... poof!", "forgot x.", "learned y!"])
    r = ex.field_learn_move(0)
    assert r["status"] == "done" and r["learned"]
    assert r["new_events"][0]["personality"] == 22 and r["new_events"][0]["slot"] == 2


def test_unknown_text_stops_with_nothing_more_pressed():
    ex = Ex(["something odd"])
    r = ex.field_learn_move(0)
    assert r["reason"] == "unexpected_text" and ex._menus_cache.log == ["A"]


def test_hm_refused_stops_and_names_the_way_out():
    """An HM is refused: the forget screen stays with its own "Which move should be forgotten?" (it contains "forgot").
    No A there; the hint names what works on that screen: another slot, or learn_move(None)."""
    ex = Ex(["which move should be forgotten?"])
    r = ex.field_learn_move(0)
    assert r["status"] == "failed" and r["reason"] == "forget_refused" and ex._menus_cache.log == ["A"]
    assert "learn_move(None)" in r["hint"] and "another slot" in r["hint"]


class OnForgetDrv(Drv):
    """On the forget screen (cb2 1); B closes it to the "Stop trying to teach X?" yes/no (cursor on YES)."""

    def __init__(self, ex, b_to_close=1):
        super().__init__(ex, [])
        self.cb2, self.b_left = 1, b_to_close

    def _snap(self):
        yes_no = self.cb2 == 2
        return NS(cb2=self.cb2, window_open=yes_no, menu={"min": 0, "max": 1}, window_height=4)

    def tap(self, k, n):
        self.presses += 1
        self.log.append(k)
        if k == "B":
            self.b_left -= 1
            if self.b_left == 0:
                self.cb2 = 2
        elif self.cb2 == 2:
            self.cb2 = 3


def test_skip_from_the_forget_screen_backs_out_to_the_overworld():
    for closes_after, log in ((1, ["B", "A"]), (2, ["B", "B", "A"])):      # 2: the HM window eats the first B
        ex = Ex([])
        ex._menus_cache = OnForgetDrv(ex, closes_after)
        r = ex.field_learn_move(None)
        assert r["status"] == "done" and r["reason"] == "skipped" and ex._menus_cache.log == log
