"""D-237 (issue 396): the game's battle turn counter as the turn clock. The `battle_turn` discovery step, the counter
read, and the actor stopping after every game turn of a locked move (singles and doubles), on scripted fakes."""
import struct

import pytest

from pipeline.battle.actor import NO_COUNTER_NOTE, BattleActor
from pipeline.battle.state import TURN_COUNTER, read_turn_counter
from pipeline.rom.discover.battle_turn import step_battle_turn, turn_candidates
from pipeline.rom.discover.core import Found
from pipeline.rom.profile import Symbol
from tests.helpers.fake_battle import BM, LAY, STRIDE, FakeBattle, FakeTables, act, bmon, make_profile, move_menu, sym, text
from tests.test_doubles_entry import KNOWN, PARTY, Tables, mon

TURN = 0x0203F200                       # the fake's gBattleResults.battleTurnCounter
THRASH = 2 << 10                        # status2 lock_confuse_turns = 2 (a LOCKED bit)
RECHARGE = 1 << 22
NAMES = {37: "Thrash", 33: "Tackle"}


class TurnFake(FakeBattle):
    """FakeBattle plus the turn counter byte (vals "turn") and status2 of battlers 0 and 2 (vals "s2", "s2b")."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.vals.setdefault("turn", 0)
        self.vals.setdefault("s2", 0)
        self.vals.setdefault("s2b", 0)
        self._apply_set()

    def _mem(self):
        mem = super()._mem()
        mem[TURN] = bytes([self.vals["turn"]])
        bm = bytearray(mem[BM])
        if any(bm):
            struct.pack_into("<I", bm, LAY["status2"], self.vals["s2"])
            struct.pack_into("<I", bm, 2 * STRIDE + LAY["status2"], self.vals["s2b"])
        mem[BM] = bytes(bm)
        return mem


def tables():
    t = FakeTables()
    t.move_names = dict(NAMES)
    return t


def profile(counter=True, **kw):
    p = make_profile(("over", "battle"), **kw)
    if counter:
        p.symbols[TURN_COUNTER] = sym(TURN, 1)
    return p


def mk(nodes, start="act", counter=True, s2=THRASH):
    f = TurnFake(nodes, start, player=bmon(255, moves=(37, 33, 0, 0), pp=(10, 10, 0, 0)), vals={"act": 0})
    a = BattleActor(f, profile(counter), tables(), reader=f.reader)
    ends = []
    real = a.conditions.end_turn
    a.conditions.end_turn = lambda: (ends.append(a.conditions.turn), real())[1]
    return f, a, ends


def thrash(lock=THRASH):
    """Thrash over three game turns: no action menu on turns 2 and 3. Each `pN` is the busy screen after turn N's
    last page (text still in the buffer) where the game's counter has already moved on."""
    return {"act": act(lambda f: {0: "move"}.get(f.vals["act"])),
            "move": move_menu(lambda f: "t1", nmoves=2),
            "t1": text("HOTWINGS used Thrash!", "t1b"),
            "t1b": text("Wild Wurmple lost\n20% of HP!", "p1"),
            "p1": text("Wild Wurmple lost\n20% of HP!", "t2", set={"turn": 1, "s2": lock}),
            "t2": text("HOTWINGS used Thrash!", "t2b"),
            "t2b": text("Wild Wurmple lost\n10% of HP!", "p2"),
            "p2": text("Wild Wurmple lost\n10% of HP!", "t3", set={"turn": 2, "s2": lock}),
            "t3": text("HOTWINGS used Thrash!", "t3b"),
            "t3b": text("Wild Wurmple lost\n5% of HP!", "act2"),
            "act2": act(None, on={"A": None}, set={"turn": 3, "s2": 0}),
            "over": {"cb2": "over"}}


def hit_turns(r):
    return {h["turn"] for e in r["new_events"] if e["type"] == "hits" for h in e["hits"]}


# -- discovery ---------------------------------------------------------------------------------------------
def test_turn_candidates_keep_a_turn_byte_and_drop_timers_rng_and_heap():
    ew_out, heap, iw = 0x02030000, 0x02000000, 0x03000000
    snaps = []
    for k in range(4):
        e, h, i = bytearray(16), bytearray(16), bytearray(16)
        e[3], e[5] = k, (0, 7, 14, 21)[k]                  # the counter; a timer
        h[2] = k                                           # a heap byte that counts alike (arenaTurnCounter)
        i[1], i[9] = k, (0, 200, 13, 77)[k]                # a second counter; the RNG
        snaps.append({ew_out: bytes(e), heap: bytes(h), iw: bytes(i)})
    assert turn_candidates(snaps) == [ew_out + 3, iw + 1]


GM, CT, CB_BATTLE, CB_OTHER, MENU, BUSY = 0x03001000, 0x03002244, 0x08002001, 0x08001001, 0x0805CD35, 0x0805B001


class DiscFake:
    """EWRAM/IWRAM a snapshot reads; each ask is the next action menu (callback and controller per ask). `turn` is the
    turn counter per ask, `menus` a count of action menus shown (alike on ordinary turns; +1 over a locked span)."""

    def __init__(self, cbs=(CB_BATTLE,) * 5, fns=(MENU,) * 5, turn=(0, 1, 2, 3, 5), menus=(0, 1, 2, 3, 4),
                 answers=()):
        self.cbs, self.fns, self.turn, self.menus, self.k = cbs, fns, turn, menus, -1
        self.answers = list(answers)
        self.ew, self.iw = bytearray(0x40000), bytearray(0x8000)
        self.asks = []

    def ask(self, q):
        self.asks.append(q)
        self.k += 1
        k = self.k
        self.ew[0x30000], self.ew[0x30010], self.ew[0x100] = self.turn[k], 7 * k, k     # counter, timer, heap byte
        self.iw[0x500], self.iw[0x4000] = self.menus[k], (0, 200, 13, 77, 9)[k]       # menu count (higher), RNG
        struct.pack_into("<I", self.iw, GM + 4 - 0x03000000, self.cbs[k])
        struct.pack_into("<I", self.iw, CT - 0x03000000, self.fns[k])
        return self.answers.pop(0) if self.answers else ""

    def read_many(self, ranges):
        return [bytes(self.iw[a - 0x03000000:a - 0x03000000 + n]) if a >= 0x03000000 else
                bytes(self.ew[a - 0x02000000:a - 0x02000000 + n]) for a, n in ranges]

    def read(self, a, n):
        return self.read_many([(a, n)])[0]


def found(old=None):
    out = Found()
    out.symbols.update(gMain=Symbol(GM, 1084, ["t"]), gBattlerControllerFuncs=Symbol(CT, 16, ["t"]))
    out.mode_signatures["battle"] = CB_BATTLE
    out.battle_signatures["action_menu"] = MENU
    if old is not None:
        out.symbols[TURN_COUNTER] = Symbol(old, 1, ["old"])
    return out


def test_step_keeps_the_candidate_a_locked_span_moves_most():
    c, out = DiscFake(), found()
    assert step_battle_turn(c, c.ask, out) is True and len(c.asks) == 5 and "Hyper Beam" in c.asks[4]
    s = out.symbols[TURN_COUNTER]
    assert (s.addr, s.size) == (0x02030000, 1) and TURN_COUNTER not in out.pending
    assert "+2 over a locked span" in s.evidence[0] and "0x03000500" not in s.evidence[0]


def test_step_a_byte_that_resets_over_the_locked_span_is_not_the_counter():
    # live (tides-05 Winona replay): a candidate fell 3 -> 0 over a switch, a faint and Rollout; mod 256 read +253
    c, out = DiscFake(turn=(0, 1, 2, 3, 10), menus=(0, 1, 2, 3, 0)), found()
    assert step_battle_turn(c, c.ask, out) is True and out.symbols[TURN_COUNTER].addr == 0x02030000
    assert "+7 over a locked span" in out.symbols[TURN_COUNTER].evidence[0]


def test_step_writes_nothing_while_candidates_stay_alike():
    for kw in ({"answers": ("", "", "", "", "skip")}, {"turn": (0, 1, 2, 3, 4)}, {"menus": (0, 1, 2, 3, 5)}):
        c, out = DiscFake(**kw), found()
        assert step_battle_turn(c, c.ask, out) is False and TURN_COUNTER not in out.symbols, kw
        p = out.pending[TURN_COUNTER]
        assert "0x02030000" in p and "0x03000500" in p and "nothing written" in p and "Hyper Beam" in p, (kw, p)
    c, out = DiscFake(menus=(0, 9, 9, 9, 9)), found()           # one candidate: no extra turn asked
    assert step_battle_turn(c, c.ask, out) is True and len(c.asks) == 4 and out.symbols[TURN_COUNTER].addr == 0x02030000


def test_step_writes_nothing_on_a_wrong_callback_or_controller():
    for kw in ({"cbs": (CB_BATTLE, CB_BATTLE, CB_OTHER, CB_BATTLE)}, {"fns": (MENU, BUSY, MENU, MENU)},
               {"fns": (MENU, MENU, MENU, MENU, BUSY)}):
        c, out = DiscFake(**kw), found()
        assert step_battle_turn(c, c.ask, out) is False, kw
        assert TURN_COUNTER not in out.symbols and "nothing written" in out.pending[TURN_COUNTER], kw


def test_step_conflict_keeps_the_recorded_address_and_a_match_keeps_it_too():
    c, out = DiscFake(), found(old=0x02031234)
    assert step_battle_turn(c, c.ask, out) is False
    assert out.symbols[TURN_COUNTER].addr == 0x02031234 and out.pending[TURN_COUNTER].startswith("conflict")
    c, out = DiscFake(answers=("",) * 4 + ("skip",)), found(old=0x03000500)     # still a candidate: kept
    assert step_battle_turn(c, c.ask, out) is True and out.symbols[TURN_COUNTER].addr == 0x03000500
    c, out = DiscFake(), found(old=0x03000500)          # the locked span rules it out (a menu count): conflict
    assert step_battle_turn(c, c.ask, out) is False and out.pending[TURN_COUNTER].startswith("conflict")


def test_step_needs_its_prerequisites_and_reads_nothing():
    c, out = DiscFake(), Found()
    assert step_battle_turn(c, c.ask, out) is False and c.asks == [] and TURN_COUNTER in out.pending


# -- read_turn_counter -------------------------------------------------------------------------------------
def test_read_turn_counter_none_without_a_verified_symbol_or_a_read():
    f = TurnFake(thrash(), "act", vals={"turn": 7})
    assert read_turn_counter(f, profile()) == 7
    assert read_turn_counter(f, profile(counter=False)) is None
    p = profile()
    p.symbols[TURN_COUNTER] = Symbol(TURN, 1, [])                     # no evidence: not verified
    assert read_turn_counter(f, p) is None

    class Broken:
        def read(self, a, n): raise OSError("bridge down")
    assert read_turn_counter(Broken(), profile()) is None


# -- singles: a locked move stops after every game turn ----------------------------------------------------
def test_locked_move_stops_once_per_game_turn():
    f, a, ends = mk(thrash())
    r1 = a.battle_turn({"move": 0})
    assert (r1["status"], r1["reason"]) == ("done", "turn") and "locked" in r1, r1
    assert f.cur == "p1" and hit_turns(r1) == {1} and len(ends) == 1 and not f.unexpected
    r2 = a.battle_turn({"advance": True})                # exactly one locked turn
    assert (r2["reason"], f.cur) == ("turn", "p2") and "locked" in r2 and hit_turns(r2) == {2}, r2
    assert len(ends) == 2
    r3 = a.battle_turn({"move": 0})                      # the forced slot: plays the last locked turn
    assert (r3["status"], r3["reason"], f.cur) == ("done", "turn", "act2") and "locked" not in r3, r3
    assert hit_turns(r3) == {3} and ends == [1, 2, 3] and a.conditions.turn == 4
    assert "turns_note" not in r1 and "turns_note" not in r3 and not f.unexpected


def test_wrong_slot_on_a_locked_turn_is_refused_with_nothing_pressed():
    f, a, _ = mk(thrash())
    a.battle_turn({"move": 0})
    before = list(f.presses)
    for slot in (1, 3, 9, True, "0"):
        r = a.battle_turn({"move": slot})
        assert (r["status"], r["reason"]) == ("failed", "illegal_action"), (slot, r)
        assert "locked" in r["hint"] and "nothing was pressed" in r["hint"], r
    assert "into Thrash" in r["hint"] and f.presses == before and f.cur == "p1"


def test_recharge_accepts_any_slot():
    f, a, ends = mk(thrash(lock=RECHARGE))
    a.battle_turn({"move": 0})
    r = a.battle_turn({"move": 1})                       # recharging: no forced move, any real slot plays the turn
    assert (r["status"], r["reason"], f.cur) == ("done", "turn", "p2"), r
    assert len(ends) == 2


def test_plain_turn_counts_one_end_turn():
    n = {"act": act(lambda f: {0: "move"}.get(f.vals["act"])), "move": move_menu(lambda f: "t1", nmoves=2),
         "t1": text("HOTWINGS used Tackle!", "t2"), "t2": text("Wild Wurmple lost\n20% of HP!", "act2"),
         "act2": act(None, on={"A": None}, set={"turn": 1})}
    f, a, ends = mk(n)
    r = a.battle_turn({"move": 1})
    assert (r["status"], r["reason"]) == ("done", "turn") and "locked" not in r, r
    assert ends == [1] and a.conditions.turn == 2 and hit_turns(r) == {1}
    r = a.battle_turn({"advance": True})                 # the same menu again: no turn passed
    assert ends == [1] and a.conditions.turn == 2


def test_without_the_symbol_the_lock_runs_on_and_says_so():
    f, a, ends = mk(thrash(), counter=False)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"], f.cur) == ("done", "turn", "act2") and "locked" not in r, r
    assert r["turns_note"] == NO_COUNTER_NOTE and len(ends) == 1 and a.conditions.turn == 2
    n = {"act": act(lambda f: {0: "move"}.get(f.vals["act"])), "move": move_menu(lambda f: "t1", nmoves=2),
         "t1": text("HOTWINGS used Tackle!", "act2"), "act2": act(None, on={"A": None})}
    f, a, _ = mk(n, counter=False)
    assert "turns_note" not in a.battle_turn({"move": 0})        # one move of ours: no note


def test_counter_drop_is_a_new_battle_and_runs_no_end_turn():
    f, a, ends = mk(thrash())
    f.vals["turn"] = 5
    call = a._begin({"type": "battle_turn", "advance": True})
    assert call.turn_ctr == 5
    f.vals["turn"] = 0
    assert a._sync_turns(call) is True and call.turn_ctr == 0 and ends == []
    f.vals["turn"] = 2
    assert a._sync_turns(call) is True and len(ends) == 2


# -- doubles ------------------------------------------------------------------------------------------------
def dnodes(ally_lock):
    lock = {"turn": 1, "s2": THRASH, "s2b": THRASH if ally_lock else 0}
    return {"t1": text("GALE used\nTackle!", "t2"),
            "t2": text("KNOT used\nTackle!", "p1"),
            "p1": text("KNOT used\nTackle!", "t3", set=lock),     # the counter moved; no menu yet
            "t3": text("GALE used\nTackle!", "nxt"),
            "nxt": {"ctrls": {2 if ally_lock else 0: "act"}, "text": "What will\nGALE do?", "on": {},
                    "set": {"turn": 2 if ally_lock else 1}},
            "over": {"cb2": "over"}}


def dmk(ally_lock):
    f = TurnFake(dnodes(ally_lock), "t1", trainer=True, double=True, party=[dict(p) for p in PARTY],
                 player=mon("Gale", 0xA0, (1, 3, 4, 107)), foe=mon("FoeA", 0xB0), ally=mon("Knot", 0xA2),
                 foe2=mon("FoeB", 0xB2))
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True)
    p.symbols[TURN_COUNTER] = sym(TURN, 1)
    return f, BattleActor(f, p, Tables(), reader=f.reader)


def test_doubles_stop_when_no_seat_of_ours_can_act():
    f, a = dmk(ally_lock=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"], f.cur) == ("done", "turn", "p1"), r
    assert a.conditions.turn == 2 and not f.unexpected


def test_doubles_run_on_while_a_seat_of_ours_can_act():
    f, a = dmk(ally_lock=False)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"], f.cur) == ("done", "turn", "nxt"), r
    assert a.conditions.turn == 2 and not f.unexpected


def test_counter_and_the_next_turns_first_page_in_one_poll():
    n = thrash()
    n["t1b"] = text("Wild Wurmple lost\n20% of HP!", "t2")
    n["t2"] = text("HOTWINGS used Thrash!", "t2b", set={"turn": 1, "s2": THRASH})
    f, a, _ = mk(n)
    r1 = a.battle_turn({"move": 0})
    assert f.cur == "t2" and "locked" in r1, r1                          # stopped before t2's page was pressed
    assert r1["hint"].count("used Thrash!") == 1, r1                    # its log holds only turn 1
    r2 = a.battle_turn({"advance": True})
    assert hit_turns(r1) == {1} and hit_turns(r2) == {2}, (hit_turns(r1), hit_turns(r2))
    assert r2["hint"].startswith("HOTWINGS used Thrash!"), r2           # the next call reads the held-back page


def test_a_turn_played_between_calls_is_counted():
    f, a, ends = mk(thrash())
    a.battle_turn({"move": 0})                           # stops at p1: counter 1
    f.vals["turn"] = 2                                   # press_buttons played turn 2
    call = a._begin({"type": "battle_turn", "advance": True})
    assert ends == [1, 2] and call.turn_ctr == 2 and call.turn_passed is False
    a._reset_battle()
    assert a._turn_ctr is None


def test_no_counter_note_skips_the_move_a_calling_move_uses():
    f, a, _ = mk(thrash(), counter=False)
    a._move_effect = lambda n: "EFFECT_METRONOME" if n == "Metronome" else None
    one = ["HOTWINGS used Metronome!", "HOTWINGS used Thrash!", "Wild Wurmple lost 20% of HP!"]
    assert a._our_moves(one) == 1
    assert a._our_moves(one + ["Wild Wurmple used Tackle!", "HOTWINGS used Metronome!", "HOTWINGS used Tackle!"]) == 2
    assert a._our_moves(["HOTWINGS used Thrash!", "HOTWINGS used Thrash!"]) == 2      # not a caller: two turns
