"""field_learn_move after the forget press: credits the Pokémon that learned, presses A only on the learn texts."""
from types import SimpleNamespace as NS

import pytest

import pipeline.exec.items as items_mod
from pipeline.exec.items import ItemsMixin
from pipeline.exec.menus import MenuDriver


@pytest.fixture(autouse=True)
def _calibrated(monkeypatch):
    """These drivers stand on the forget screen without an EWRAM: the calibration (tested on the actor) finds address 0."""
    monkeypatch.setattr(items_mod, "calibrate_cursor", lambda c, tap, start=None: ([0], ""))


class Drv:
    """Cursor on the forget screen already; after the forget A the screen shows `texts` one by one, then the overworld."""

    def __init__(self, ex, texts):
        self.ex, self.texts, self.presses, self.log = ex, list(texts), 0, []
        self.c = NS(read=lambda a, n: bytes([0]), advance=lambda n: None)

    yes_no, sel_cursor, press_once = MenuDriver.yes_no, MenuDriver.sel_cursor, MenuDriver.press_once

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
        self.profile = NS(mode_signatures={"move_forget": 1}, symbols={}, battle_signatures={})
        self._menus_cache = Drv(self, texts)
        self._items_cache = {682: {"id": 682, "name": "Hm01", "tm_move": 15}, 600: {"id": 600, "name": "Tm19", "tm_move": 2}}

    def _state(self):
        return NS(party=self.party, summary=lambda: {})


def test_non_lead_learner_is_credited():
    ex = Ex(["1, 2 and... poof!", "forgot x.", "learned y!"])
    r = ex.field_learn_move(0)
    assert r["status"] == "done" and r["learned"]
    assert r["new_events"][0]["personality"] == 22 and r["new_events"][0]["slot"] == 2


def test_unknown_text_stops_with_nothing_more_pressed():
    ex = Ex(["something odd"])
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Y", "seen": True}   # on its forget screen
    r = ex.field_learn_move(0)
    assert r["reason"] == "unexpected_text" and ex._menus_cache.log == ["A"]
    assert ex._tm_pending is None           # a later learn is never taken for this TM's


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

    def message(self):
        return {2: "stop trying to teach y?", 3: "m0 did not learn y."}.get(self.cb2, "")

    def tap(self, k, n):
        self.presses += 1
        self.log.append(k)
        if k == "B":
            self.b_left -= 1
            if self.b_left == 0:
                self.cb2 = 2
        elif self.cb2 in (2, 3):
            self.cb2 += 1


def test_skip_from_the_forget_screen_backs_out_to_the_overworld():
    for closes_after, log in ((1, ["B", "A"]), (2, ["B", "B", "A"])):      # 2: the HM window eats the first B
        ex = Ex([])
        ex._menus_cache = OnForgetDrv(ex, closes_after)
        r = ex.field_learn_move(None)
        assert r["status"] == "done" and r["reason"] == "skipped" and ex._menus_cache.log == log


def test_hm_slot_refused_before_any_press():
    """The learner is the party slot the item was used on (gPartyMenu.slotId = the party cursor byte, here slot 2): its
    move in the chosen slot is Cut, an HM, so forget_refused comes back before anything is pressed."""
    ex = Ex(["1, 2 and... poof!"])
    ex.profile.symbols["gPartyMenuCursor"] = NS(addr=0)
    ex._menus_cache.c = NS(read=lambda a, n: bytes([1]), advance=lambda n: None)
    ex.party[1].moves = [1, 15, 3, 4]
    r = ex.field_learn_move(1)
    assert r["status"] == "failed" and r["reason"] == "forget_refused" and ex._menus_cache.log == []
    assert "HM" in r["hint"] and "learn_move(None)" in r["hint"]
    ex.party[1].moves = [1, 2, 3, 4]
    assert ex.field_learn_move(1)["status"] == "done"            # a TM move in that slot: forgotten as usual


@pytest.mark.parametrize("allowed", [True, False, None])     # None: the profile does not say
def test_hm_slot_by_what_the_profile_says(allowed):
    """Move 15 is HM01's: forgotten like any other where the game allows it, else refused with nothing pressed."""
    def run(moves, forget, items=None):
        ex = Ex(["1, 2 and... poof!"])
        ex.profile.mechanics = {} if allowed is None else {"can_forget_hm": allowed}
        ex.profile.symbols["gPartyMenuCursor"] = NS(addr=5)                             # learner: party slot 1
        ex._menus_cache.c = NS(read=lambda a, n: bytes([1 if a == 5 else forget]), advance=lambda n: None)
        ex._items_cache = items or ex._items_cache
        ex.party[1].moves = moves
        r = ex.field_learn_move(forget)
        return r["status"], r["reason"], bool(ex._menus_cache.log)

    done = ("done", "replaced", True)
    assert run([1, 15, 3, 4], 1) == (done if allowed is True else ("failed", "forget_refused", False))
    assert run([1, 15, 3, 4], 0) == done                      # another slot of an HM knower
    assert run([1, 2, 3, 4], 1) == done                       # no HM known
    assert run([1, 15, 3, 4], 1, {600: {"id": 600, "name": "Tm19", "tm_move": 2}}) == done   # a table without HMs


def test_a_screen_that_stays_is_not_called_an_hm_where_hms_can_be_forgotten():
    ex = Ex(["which move should be forgotten?"])
    ex.profile.mechanics = {"can_forget_hm": True}
    r = ex.field_learn_move(0)
    assert r["reason"] == "forget_refused" and "is an HM move" not in r["hint"]


Q = ("m0 wants to learn the move y. however, m0 already knows four moves. "
     "should a move be deleted and replaced with y?")


class PagedDrv(Drv):
    """The party menu's real question (expansion 1.9.3 strings.c gText_PkmnNeedsToReplaceMove): ONE gStringVar4 with two
    page breaks. Each page prints for PRINT frames and an A while it prints only speeds it up; the YES/NO opens after
    the third page (Task_ReplaceMoveYesNo). YES -> "Which move should be forgotten?" -> A -> the forget screen (cb2 1);
    B on the YES/NO -> "Stop trying to teach y?" (YES/NO, cursor on YES) -> A -> overworld."""
    PRINT = 100

    def __init__(self, ex, msg=Q):
        super().__init__(ex, [])
        self.msg, self.page, self.t, self.st, self.fcur, self.turns = msg, 0, 0, "question", 0, 0
        self.learns = True
        self.skip_shown = True
        self.c = NS(read=lambda a, n: bytes([self.fcur if self.st == "forget" else 0]), advance=self._adv)

    def _adv(self, n):
        self.t += n

    def _yes_no_open(self):
        return self.st == "stop" or (self.st == "question" and self.page == 2 and self.t >= self.PRINT)

    def _snap(self):
        yn = self._yes_no_open()
        return NS(cb2=1 if self.st == "forget" else 5, window_open=yn, menu={"min": 0, "max": 1}, window_height=4 if yn else 2)

    def move_cursor(self, sym, target, what):
        self.fcur = target

    def screen(self):     # the Poof pages print on the party menu (Task_ReturnToPartyMenuWhileLearningMove)
        return {"forget": "other", "done": "overworld"}.get(self.st, "party_menu")

    def message(self):
        return self.texts[0] if self.st == "texts" else self.msg

    def wait(self, pred, polls=8):
        for _ in range(polls):
            if pred():
                return True
            self.t += 15
        return False

    def tap(self, k, n):
        self.presses += 1
        self.log.append(k)
        self.t += n
        if self.st == "question" and not self._yes_no_open():
            assert k == "A" and self.msg == Q, f"{k} pressed on {self.msg!r}"
            if self.t - n >= self.PRINT:
                self.page, self.t, self.turns = self.page + 1, 0, self.turns + 1
            else:
                self.t = self.PRINT                     # sped up, the page stays
        elif self.st == "question":
            self.st, self.msg = ("which", "which move should be forgotten?") if k == "A" else ("stop", "stop trying to teach y?")
        elif self.st == "which":
            self.st = "forget"
        elif self.st == "forget":
            self.st, self.texts = "texts", ["1, 2 and... poof!", "m0 forgot x.", "and...", "m0 learned y!"]
        elif self.st == "texts":
            if self.texts.pop(0) == "and..." and self.learns:   # SetMonMoveSlot only after the Poof text's last page
                self.ex.party[0].moves = [1, 2, 9, 4]   # slot 1 learned move 9 in place of move 3
            if not self.texts:
                self.st = "done"
        elif self.st == "stop":                         # YES -> "m0 did not learn y." until a press
            self.st, self.msg = ("didnot", "m0 did not learn y.") if self.skip_shown else ("done", self.msg)
        elif self.st == "didnot":
            self.st = "done"


def test_handover_on_page_one_turns_two_pages_then_replaces():
    """use_item hands over as soon as gStringVar4 holds the question (page 1 of 3): learn_move turns exactly the two
    remaining pages, answers YES, picks the slot and the move is replaced."""
    ex = Ex([])
    ex._menus_cache = d = PagedDrv(ex)
    r = ex.field_learn_move(2)
    assert r["status"] == "done" and r["reason"] == "replaced" and r["learned"], r
    assert d.turns == 2 and ex.party[0].moves == [1, 2, 9, 4]
    assert r["new_events"][0]["forgot"] == 3
    assert d.log[-4:] == ["B"] * 4              # the four result pages, turned by _scenes after reading each


class PrinterDrv(PagedDrv):
    """PagedDrv with the text printer readable: it stops after a page's \\p until its A, which acts ``late`` frames after
    it goes down (an A pressed meanwhile waits its turn). ``page``: where the player left the question."""
    VAR = 4100

    def __init__(self, ex, late, prints, page=0):
        super().__init__(ex)
        self.late, self.PRINT, self.page, self.queue, self.now, self.yes, self.at = late, prints, page, [], 0, 0, []
        ex.client = NS(read=lambda a, n: b"\xfb" if a % 100 == 99 else b"\x00")          # \\p ends every hundred
        ex.profile.symbols["gStringVar4"] = NS(addr=self.VAR + 50, size=1000)
        ex._printer_ptrs = lambda: (self.VAR + 100 * self.page + (100 if self.t >= self.PRINT and self.page < 2 else 60),)

    def _adv(self, n):
        for _ in range(n):
            self.now, self.t = self.now + 1, self.t + 1
            while self.queue and self.queue[0][0] <= self.now:
                k = self.queue.pop(0)[1]
                self.yes += k == "A" and self.st == "question" and self._yes_no_open()
                presses, log = self.presses, list(self.log)
                super().tap(k, 0)
                self.presses, self.log = presses, log

    def tap(self, k, n):
        self.presses += 1
        self.log.append(k)
        self.at.append(self.now)
        self.queue.append((self.now + (self.late if self.st == "question" else 1), k))
        self._adv(24 + n)

    def wait(self, pred, polls=8):
        for _ in range(polls):
            if pred():
                return True
            self._adv(15)
        return False


@pytest.mark.parametrize("page", [0, 1])
@pytest.mark.parametrize("late, prints", [(1, 5), (1, 100), (30, 40), (52, 5), (52, 100), (1, 500)])
@pytest.mark.parametrize("forget", [None, 2])
def test_pages_are_turned_once_each_and_a_no_is_never_a_yes(late, prints, page, forget):
    _turn_pages(late, prints, page, forget)


@pytest.mark.parametrize("late", [60, 100])
@pytest.mark.parametrize("page", [0, 1])
def test_a_page_that_turns_later_than_the_wait_never_answers_yes(late, page):
    _turn_pages(late, 40, page, None)


def test_a_page_that_never_turns_gets_one_a_and_is_a_failure():
    ex = Ex([])
    ex._menus_cache = d = PrinterDrv(ex, 10**6, 40, 1)
    r = ex.field_learn_move(None)
    assert (r["status"], r["reason"], d.log) == ("interrupted", "menu_desync", ["A"]), r


def _turn_pages(late, prints, page, forget):
    ex = Ex([])
    ex._menus_cache = d = PrinterDrv(ex, late, prints, page)
    r = ex.field_learn_move(forget)
    d._adv(300)
    assert d.yes == (0 if forget is None or prints == 500 else 1), r
    if prints == 500:                                               # longer than the whole wait: said, not claimed
        assert (r["status"], r["reason"]) == ("interrupted", "menu_desync") and ex.party[0].moves == [1, 2, 3, 4], r
        return
    assert (r["status"], r["reason"], d.turns) == ("done", "skipped" if forget is None else "replaced", 2 - page), r
    assert ex.party[0].moves == ([1, 2, 3, 4] if forget is None else [1, 2, 9, 4])
    assert prints <= d.at[0] <= prints + 30                         # as soon as the page waits, never while it prints


def test_replace_that_changes_no_move_is_not_reported_done():
    """The pages go by but RAM shows no new move: the result says so instead of done/replaced with learned=False."""
    ex = Ex([])
    ex._menus_cache = d = PagedDrv(ex)
    d.learns = False
    r = ex.field_learn_move(2)
    assert r["status"] == "failed" and r["reason"] == "not_verified" and not r["learned"] and r["new_events"] == [], r
    assert "team" in r["hint"]


def test_handover_on_page_one_declines_at_the_yes_no():
    ex = Ex([])
    ex._menus_cache = d = PagedDrv(ex)
    r = ex.field_learn_move(None)
    assert r["status"] == "done" and r["reason"] == "skipped", r
    assert d.turns == 2 and d.log[-3:] == ["B", "A", "B"] and ex.party[0].moves == [1, 2, 3, 4]   # B: "did not learn"


def test_other_party_menu_text_presses_nothing():
    ex = Ex([])
    ex._menus_cache = d = PagedDrv(ex, msg="m0 learned y!")
    r = ex.field_learn_move(0)
    assert r["status"] == "failed" and r["reason"] == "not_my_turn" and d.log == []


def test_tm_handed_over_reports_the_count_after_the_learn_and_the_move_slot():
    """audit r2 #12, #13: use_item handed a TM over at the question (the game spends it only after the learn); the
    learn reads the bag again, logs tm_taught with the item and move_slot (the new move's index), and the item_used."""
    ex = Ex([])
    ex._menus_cache = PagedDrv(ex)
    ex._items_cache[600]["pocket"] = "TM/HM"
    ex.party[0].__dict__.update(species=7, hp=10, level=9, status=0, pp=[5, 5, 5, 5])
    bag = {"TM/HM": [{"id": 600, "qty": 1}]}
    ex._read_bag = lambda: bag
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Y"}
    orig = ex._menus_cache.tap

    def tap(k, n):          # the game removes the TM once the move is written
        orig(k, n)
        if ex.party[0].moves == [1, 2, 9, 4]:
            bag["TM/HM"][0]["qty"] = 0
    ex._menus_cache.tap = tap
    r = ex.field_learn_move(2)
    assert r["status"] == "done" and r["qty"] == {"before": 1, "after": 0}, r
    ev = r["new_events"][0]
    assert ev["type"] == "tm_taught" and ev["item"] == "Tm19" and ev["move_slot"] == 2 and ev["slot"] == 1, ev
    assert r["item_event"]["type"] == "item_used" and r["item_event"]["item"] == "Tm19"
    assert ex._tm_pending is None


def test_a_plain_learn_has_move_slot_and_no_item():
    ex = Ex(["1, 2 and... poof!", "forgot x.", "learned y!"])
    r = ex.field_learn_move(0)
    ev = r["new_events"][0]
    assert ev["type"] == "move_learned" and ev["move_slot"] == 0 and "item" not in ev and "qty" not in r


def test_a_declined_tm_learn_spends_nothing_and_logs_no_item():
    ex = Ex([])
    ex._menus_cache = PagedDrv(ex)
    ex._items_cache[600]["pocket"] = "TM/HM"
    ex._read_bag = lambda: {"TM/HM": [{"id": 600, "qty": 1}]}
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Y"}
    r = ex.field_learn_move(None)
    assert r["status"] == "done" and r["reason"] == "skipped" and r["qty"] == {"before": 1, "after": 1}, r
    assert not any(e["type"] == "tm_taught" for e in r["new_events"]) and "item_event" not in r
    assert ex._tm_pending is None


def test_a_stale_tm_never_turns_a_later_learn_into_tm_taught():
    """use_item(TM) handed over, learn_move came back early (not_my_turn) and the player finished the TM by hand;
    later a move tutor asks the same party-menu question for another move: a move_learned, no tm_taught, no item_used."""
    ex = Ex([])
    ex._items_cache[600]["pocket"] = "TM/HM"
    ex._read_bag = lambda: {"TM/HM": [{"id": 600, "qty": 0}]}
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Surf"}
    ex._menus_cache = PagedDrv(ex, msg="m0 learned surf!")
    assert ex.field_learn_move(0)["reason"] == "not_my_turn" and ex._tm_pending is None
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Surf"}   # cleared or not: a tutor's question
    ex._menus_cache = PagedDrv(ex)
    r = ex.field_learn_move(2)
    assert r["status"] == "done" and r["new_events"][0]["type"] == "move_learned", r
    assert "item_event" not in r and "qty" not in r and ex._tm_pending is None


def test_a_tm_learn_that_failed_leaves_no_tm_for_a_later_forget_screen():
    """The TM's question was seen, then a MenuError closed the menus: a later learn on the forget screen (reached
    another way) is a move_learned, with no item_used of the TM."""
    ex = Ex([])
    ex._items_cache[600]["pocket"] = "TM/HM"
    ex._read_bag = lambda: {"TM/HM": [{"id": 600, "qty": 1}]}
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Y"}
    ex._menus_cache = d = PagedDrv(ex)
    d.sel_cursor = lambda: 1                    # the YES/NO cursor is not on YES
    r = ex.field_learn_move(2)
    assert (r["status"], r["reason"]) == ("interrupted", "menu_desync") and ex._tm_pending is None, r
    ex._menus_cache = Drv(ex, ["1, 2 and... poof!", "forgot x.", "learned y!"])
    r = ex.field_learn_move(0)
    assert r["new_events"][0]["type"] == "move_learned" and "item_event" not in r and "qty" not in r, r


TABLES = NS(species=lambda i: NS(name={256: "Combusken", 257: "Blaziken"}[i]),
            move_id=lambda n: {"rock tomb": 317}.get(n.lower()), move=lambda i: NS(name={317: "Rock Tomb"}[i]))
ROCK_TOMB_Q = Q.replace("with y?", "with rock tomb?")


def test_a_cancelled_tm_learn_logs_move_skipped_with_the_tm(monkeypatch):
    """live round 2 fault 12: TM39 on a member with four moves, learn_move(None): one move_skipped naming the move and the
    TM (the learner is the party slot the item was used on, gPartyMenuCursor), still no tm_taught or item use."""
    ex = Ex([])
    ex.profile.symbols["gPartyMenuCursor"] = NS(addr=0)
    ex._items_cache[600] = {"id": 600, "name": "TM39", "pocket": "TM/HM"}
    ex._read_bag = lambda: {"TM/HM": [{"id": 600, "qty": 1}]}
    ex._tm_pending = {"item": "TM39", "item_id": 600, "qty_before": 1, "move": "Rock Tomb"}
    monkeypatch.setitem(globals(), "Q", ROCK_TOMB_Q)          # PagedDrv checks every A against Q
    ex._menus_cache = PagedDrv(ex, msg=ROCK_TOMB_Q)
    r = ex.field_learn_move(None)
    assert r["status"] == "done" and r["reason"] == "skipped" and r["qty"] == {"before": 1, "after": 1}, r
    assert r["new_events"] == [{"type": "move_skipped", "move": "Rock Tomb", "slot": 1, "personality": 11,
                                "item": "TM39"}], r
    assert "item_event" not in r and ex._tm_pending is None
    assert r["hint"].endswith("did not learn Rock Tomb")          # the hint names the move (task 30 misleading text)


def test_a_cancelled_plain_learn_names_the_move_from_the_question(monkeypatch):
    ex = Ex([])
    ex.battle = NS(tables=TABLES)
    ex.profile.symbols["gPartyMenuCursor"] = NS(addr=0)
    monkeypatch.setitem(globals(), "Q", ROCK_TOMB_Q)
    ex._menus_cache = d = PagedDrv(ex, msg=ROCK_TOMB_Q)
    orig = d.tap

    def tap(k, n):
        orig(k, n)
        if d.st == "stop":
            d.msg = "stop trying to teach rock tomb?"
    d.tap = tap
    r = ex.field_learn_move(None)
    assert r["new_events"] == [{"type": "move_skipped", "move": "Rock Tomb", "slot": 1, "personality": 11}], r


def test_field_evolutions_name_their_species():
    """D-189 for the field: `from` / `to` are names, `to_species` the id (both the learn's and use_item's events)."""
    ex = Ex(["1, 2 and... poof!", "forgot x.", "learned y!"])
    ex.battle = NS(tables=TABLES)
    ex.party[1].species = 256
    d, orig = ex._menus_cache, ex._menus_cache.tap

    def tap(k, n):
        orig(k, n)
        if not d.texts:
            ex.party[1].species = 257
    d.tap = tap
    r = ex.field_learn_move(0)
    evo = [e for e in r["new_events"] if e["type"] == "evolution"]
    assert evo and evo[0] | {"slot": 0} == {"type": "evolution", "from": "Combusken", "to": "Blaziken", "to_species": 257,
                                            "slot": 0, "personality": 22}, r
    mon = NS(personality=5, species=256, level=36, moves=[1, 0, 0, 0], hp=10, status=0, pp=[1, 0, 0, 0])
    ev = ex._use_events(mon, NS(**{**vars(mon), "species": 257}), 1, False, "Fire Stone")["new"]
    assert ev == [{"type": "evolution", "from": "Combusken", "to": "Blaziken", "to_species": 257, "slot": 1,
                   "personality": 5}]


def test_a_skip_the_game_never_confirmed_is_not_logged():
    """As the battle learn: A on "Stop trying to teach X?" dropped (no "did not learn" page): no move_skipped, failed."""
    ex = Ex([])
    ex._menus_cache = d = PagedDrv(ex)
    d.skip_shown = False
    r = ex.field_learn_move(None)
    assert (r["status"], r["reason"]) == ("failed", "not_verified") and r["new_events"] == [], r
    assert "not confirmed" in r["hint"]


def test_a_skip_with_nothing_readable_marks_it_unknown():
    """No gPartyMenuCursor, tables unreadable, or a stop text that names no move: nulls, each listed in `unknown`."""
    for stop in ("stop trying to teach y?", "stop trying to teach"):
        ex = Ex([])
        ex._menus_cache = d = PagedDrv(ex)
        orig = d.tap

        def tap(k, n, d=d, orig=orig, stop=stop):
            orig(k, n)
            if d.st == "stop":
                d.msg = stop
        d.tap = tap
        r = ex.field_learn_move(None)
        assert r["new_events"] == [{"type": "move_skipped", "move": None, "slot": None, "personality": None,
                                    "unknown": ["move", "slot", "personality"]}], (stop, r)


def test_unreadable_tables_keep_the_species_ids():
    ex = Ex([])
    mon = NS(personality=5, species=256, level=36, moves=[1, 0, 0, 0], hp=10, status=0, pp=[1, 0, 0, 0])
    ev = ex._use_events(mon, NS(**{**vars(mon), "species": 257}), 1, False, "Fire Stone")["new"]
    assert ev[0] == {"type": "evolution", "from": 256, "to": 257, "to_species": 257, "slot": 1, "personality": 5}


def test_paging_desync_and_calibration_failure_clear_the_tm(monkeypatch):
    """Round 2's rule: every exit of a TM's learn clears _tm_pending."""
    ex = Ex([])
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Y"}
    ex._menus_cache = d = PagedDrv(ex)
    d._yes_no_open = lambda: False                      # the YES/NO never opens after the pages
    assert ex.field_learn_move(0)["reason"] == "menu_desync" and ex._tm_pending is None
    monkeypatch.setattr(items_mod, "calibrate_cursor", lambda c, tap, start=None: (None, "no byte moved"))
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Y"}
    ex._menus_cache = PagedDrv(ex)
    r = ex.field_learn_move(2)
    assert (r["status"], r["reason"]) == ("failed", "menu_desync") and ex._tm_pending is None, r


def test_a_tm_forget_with_one_cursor_byte_is_calibrated_as_before(monkeypatch):
    """note 369: the TM path passes the opening row 0; with a single matching byte nothing changes."""
    import pipeline.battle.learn as learn_mod
    from tests.test_actor_learn import Ewram
    monkeypatch.setattr(items_mod, "calibrate_cursor", learn_mod.calibrate_cursor)
    e = Ewram()
    ex = Ex(["1, 2 and... poof!", "forgot x.", "learned y!"])
    d = ex._menus_cache
    d.c = NS(read=lambda a, n: e.read_many([(a, n)])[0], read_many=e.read_many, advance=e.advance)
    d.move_cursor = MenuDriver.move_cursor.__get__(d)
    keys, tap = [], d.tap

    def ewram_tap(k, n):
        keys.append(k)
        if k in ("Up", "Down"):
            e.tap(k)
        else:
            tap(k, n)
    d.tap = ewram_tap
    r = ex.field_learn_move(2)
    assert r["status"] == "done" and r["learned"], r
    assert keys[:7] == ["Down", "Down", "Up", "Up", "Down", "Down", "A"] and e.m[Ewram.CUR] == 2


def _ewram_forget(monkeypatch, copy, forget, after_cal=None, tm=False):
    """field_learn_move(forget) on an Ewram forget screen with a twin byte that copies the cursor through calibration,
    then reads copy(row) (written after each Up/Down; after_cal(driver) runs once the cursor reached the slot).
    tm: a TM's learn (the fake party has no species for its done path, so only for a refusal).
    Returns (ex, result, keys, cursor row at each A)."""
    import pipeline.battle.learn as learn_mod
    from tests.test_actor_learn import Ewram
    monkeypatch.setattr(items_mod, "calibrate_cursor", learn_mod.calibrate_cursor)
    e = Ewram(twin=0)
    ex = Ex(["1, 2 and... poof!", "forgot x.", "learned y!"])
    if tm:
        ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Y", "seen": True}
    d = ex._menus_cache
    d.c = NS(read=lambda a, n: e.read_many([(a, n)])[0], read_many=e.read_many, advance=e.advance)
    d.move_cursor = MenuDriver.move_cursor.__get__(d)
    keys, at_a, tap = [], [], d.tap

    def ewram_tap(k, n):
        keys.append(k)
        if k in ("Up", "Down"):
            e.tap(k)
            if len(keys) > 4:                          # calibration (4 keys) done: the twin reads copy(row)
                e.m[0x100] = copy(e.m[Ewram.CUR])
                if after_cal and e.m[Ewram.CUR] == forget:
                    after_cal(d)
        else:
            at_a.append(e.m[Ewram.CUR])
            tap(k, n)
    d.tap = ewram_tap
    return ex, ex.field_learn_move(forget), keys, at_a


@pytest.mark.parametrize("copy", [lambda row: row - 1, lambda row: row + 1], ids=["lag", "jump"])
def test_a_tm_forget_drops_a_copy_that_parts_during_navigation(monkeypatch, copy):
    """Review of note 369, superseded: the real byte reads the wanted row, the parting copy is dropped, A on slot 2."""
    ex, r, keys, at_a = _ewram_forget(monkeypatch, copy, 2)
    assert keys[:7] == ["Down", "Down", "Up", "Up", "Down", "Down", "A"] and at_a[0] == 2, (r, keys)
    assert r["status"] == "done" and r["learned"], r


def test_a_tm_forget_live_copy_stuck_at_row_2_forgets_slot_3(monkeypatch):
    """Live: the copy tracks rows 0-2 then sticks at 2; the TM forget of slot 3 drops it and presses A on row 3."""
    ex, r, keys, at_a = _ewram_forget(monkeypatch, lambda row: min(row, 2), 3)
    assert keys[:8] == ["Down", "Down", "Up", "Up", "Down", "Down", "Down", "A"] and at_a[0] == 3, (r, keys)
    assert r["status"] == "done" and r["learned"], r


def test_a_tm_forget_with_no_candidate_on_the_wanted_row_presses_no_a(monkeypatch):
    """Both bytes stop moving after calibration (the real cursor too): the cursor is stuck (MenuError: interrupted,
    menu_desync), no A, the TM is cleared."""
    import pipeline.battle.learn as learn_mod
    from tests.test_actor_learn import Ewram
    monkeypatch.setattr(items_mod, "calibrate_cursor", learn_mod.calibrate_cursor)
    e = Ewram(twin=0)
    ex = Ex([])
    ex._tm_pending = {"item": "Tm19", "item_id": 600, "qty_before": 1, "move": "Y", "seen": True}
    d = ex._menus_cache
    d.c = NS(read=lambda a, n: e.read_many([(a, n)])[0], read_many=e.read_many, advance=e.advance)
    d.move_cursor = MenuDriver.move_cursor.__get__(d)
    d.screen = lambda: "other"
    keys = []

    def ewram_tap(k, n):
        keys.append(k)
        if k in ("Up", "Down") and len(keys) <= 4:     # after calibration every key is dropped
            e.tap(k)
    d.tap = ewram_tap
    r = ex.field_learn_move(2)
    assert (r["status"], r["reason"]) == ("interrupted", "menu_desync") and "stuck at 0 on Down" in r["hint"], r
    assert "A" not in keys and ex._tm_pending is None, keys


def test_a_tm_forget_refuses_when_the_kept_bytes_part_before_a(monkeypatch):
    """Both bytes read slot 2 after the last Down, then the copy reads 4 at the check before A: refused, no A."""
    def part(d):
        read, n = d.c.read, [0]

        def rd(a, k):
            if a == 0x02000100:
                n[0] += 1
                if n[0] > 2:                           # 1, 2: move_cursor's reads after the Down; 3: the check before A
                    return bytes([4])
            return read(a, k)
        d.c.read = rd
    ex, r, keys, at_a = _ewram_forget(monkeypatch, lambda row: row, 2, part, tm=True)
    assert (r["status"], r["reason"]) == ("failed", "menu_desync") and "candidate bytes disagree" in r["hint"], r
    assert keys == ["Down", "Down", "Up", "Up", "Down", "Down"] and at_a == [] and ex._tm_pending is None


RQ = "m0 is trying to learn y. but m0 can't learn more than four moves. delete an older move to make room for y?"


class RelearnDrv(PagedDrv):
    """The move relearner (odyssey-01-6 e023409..e023427): its own screen ("other") pages the question RQ to a YES/NO;
    YES -> "Which move should be forgotten?" waits for an A -> the forget screen (cb2 1) -> A: the move is written, the
    fade back still shows "which move..." for FADE frames, the Poof pages, then the tutor's field line (dialogue)."""
    FADE = 30

    def __init__(self, ex, st="question"):
        super().__init__(ex, msg=RQ)
        self.st = st
        if st == "which":
            self.msg = "which move should be forgotten?"

    def _adv(self, n):
        self.t += n
        if self.st == "fade" and self.t >= self.FADE:
            self.st, self.texts = "texts", ["1, 2 and... poof!", "m0 forgot x. and... m0 learned y!"]

    def wait(self, pred, polls=8):
        for _ in range(polls):
            if pred():
                return True
            self._adv(15)
        return False

    def screen(self):
        return {"field": "dialogue", "done": "overworld"}.get(self.st, "other")

    def message(self):
        return {"texts": (self.texts or [""])[0], "field": "come back with a heart scale."}.get(self.st, self.msg)

    def tap(self, k, n):
        self.presses += 1
        self.log.append(k)
        if self.st == "question" and not self._yes_no_open():
            assert k == "A"
            self.page, self.t, self.turns = ((self.page + 1, 0, self.turns + 1) if self.t >= self.PRINT
                                             else (self.page, self.PRINT, self.turns))
            return
        self.t += n
        if self.st == "question":
            assert k == "A"
            self.st, self.msg = "which", "which move should be forgotten?"
        elif self.st == "which":
            assert k == "A"
            self.st = "forget"
        elif self.st == "forget":
            assert k == "A"
            self.ex.party[0].moves = [1, 2, 3, 9]       # written on the return from the forget screen
            self.st, self.t = "fade", 0
        elif self.st == "texts":
            self.texts.pop(0)
            if not self.texts:
                self.st = "field"
        elif self.st == "field":
            self.st = "done"


@pytest.mark.parametrize("st", ["question", "which"])
def test_relearner_forget_is_learn_moves_turn_and_logs_the_move(st):
    """At the relearner's question (paged on its own screen) or at its "Which move should be forgotten?" (where the
    live call stopped with not_my_turn), learn_move(3) forgets slot 3 and logs move_learned."""
    ex = Ex([])
    ex._menus_cache = d = RelearnDrv(ex, st)
    r = ex.field_learn_move(3)
    assert r["status"] == "done" and r["reason"] == "replaced" and d.st == "done", r
    ev = r["new_events"][0]
    assert ev["type"] == "move_learned" and ev["move"] == 9 and ev["forgot"] == 4 and ev["slot"] == 1, ev


def test_relearner_no_is_refused_with_nothing_pressed():
    ex = Ex([])
    ex._menus_cache = d = RelearnDrv(ex)
    r = ex.field_learn_move(None)
    assert r["status"] == "failed" and r["reason"] == "not_supported" and d.log == []


@pytest.mark.parametrize("text, move", [("m0 did not learn the move rock tomb.", "Rock Tomb"), ("m0 did not learn it.", None)])
def test_a_field_decline_the_game_does_not_ask_to_confirm_is_a_skip_with_no_a(monkeypatch, text, move):
    """P_ASK_MOVE_CONFIRMATION FALSE: B at the YES/NO prints "did not learn" at once. No A may follow the B; a text naming
    no move is marked unknown, not guessed."""
    ex = Ex([])
    ex.battle = NS(tables=TABLES)
    ex.profile.symbols["gPartyMenuCursor"] = NS(addr=0)
    monkeypatch.setitem(globals(), "Q", ROCK_TOMB_Q)
    ex._menus_cache = d = PagedDrv(ex, msg=ROCK_TOMB_Q)
    orig = d.tap

    def tap(k, n):
        asked = d.st == "question"
        orig(k, n)
        if asked and d.st == "stop":
            d.st, d.msg = "didnot", text
    d.tap = tap
    r = ex.field_learn_move(None)
    assert (r["status"], r["reason"], r["learned"]) == ("done", "skipped", False), r
    assert "A" not in d.log[d.log.index("B"):] and ex.party[0].moves == [1, 2, 3, 4]
    assert r["new_events"] == [{"type": "move_skipped", "move": move, "slot": 1, "personality": 11,
                                **({} if move else {"unknown": ["move"]})}], r
