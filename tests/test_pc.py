"""pc_deposit / pc_withdraw / pc_move / bury / bench / unbench against a simulated PC, plus the PC rules.

`PcGame` is a RAM-level fake of the Center PC: PC menu -> storage main menu -> the box screen (deposit, withdraw
and move modes) with its cursor bytes, the Pokémon menu array, the box chooser and the yes/no prompt. The tools
only ever see RAM through the client, the ROM text tables and `read_storage`'s shape (injected as `_read_pc`)."""
import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.menus import MenuError
from pipeline.exec.pc import PcDriver
from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import EWRAM, IWRAM
from pipeline.rom.profile import Profile, Symbol
import dataclasses

from pipeline.state.reader import GameState, Obj
from pipeline.world.mapdata import MapData, ObjectEvent
from pipeline.world.world import World
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.test_nuzlocke_engine import Sink, env, make_engine, mon, st  # noqa: F401 - env is a fixture

EW, IW = EWRAM[0], IWRAM[0]
GMAIN, LOCK, SMENU, GWIN, STR4 = IW + 0x14B4, IW + 0x0644, EW + 0x18AD4, EW + 0x3B9C0, EW + 0x3B124
PTR, STORAGE, COUNT = IW + 0x51C0, EW + 0xFF74, EW + 0x19C1D
AREA, POS, ITEMS, CHOOSE = EW + 0x1A174, EW + 0x1A175, EW + 0x21720, EW + 0x22B4C
CB_OVER, CB_PSS = 0x08179791, 0x081BBC35
MAIN_TBL, NAMES_TBL, TEXTS = 0x2000, 0x2100, 0x1000
MAIN = ["MOVE POKéMON", "DEPOSIT POKéMON", "WITHDRAW POKéMON", "MOVE ITEMS", "SEE YA!"]
NAMES = ["SOMEONE'S PC", "LANETTE'S PC", "'s PC", "LOG OFF"]
MENU_WORDS = ["STORE", "SUMMARY", "MARK", "RELEASE", "CANCEL", "WITHDRAW", "MOVE", "PLACE"]
BOXES = 14
W_PC, W_MENU = 1, 4


def make_rom():
    rom, pos, ptrs = bytearray(0x4000), TEXTS, {}
    for t in MAIN + NAMES + MENU_WORDS:
        if t in ptrs:
            continue
        raw = encode_text(t)
        rom[pos:pos + len(raw)] = raw
        ptrs[t] = ROM_BASE + pos
        pos += len(raw) + 2
    for i, t in enumerate(MAIN):
        struct.pack_into("<II", rom, MAIN_TBL + 8 * i, ptrs[t], ptrs["CANCEL"])
    for i, t in enumerate(NAMES):
        struct.pack_into("<I", rom, NAMES_TBL + 4 * i, ptrs[t])
    return RomImage.from_bytes(bytes(rom)), ptrs


ROM, PTRS = make_rom()


def sym(a, n=4):
    return Symbol(a, n, ["t"])


def make_profile():
    s = {"gMain": sym(GMAIN, 1084), "sMenu": sym(SMENU, 12), "sLockFieldControls": sym(LOCK, 1),
         "gWindows": sym(GWIN, 384), "gStringVar4": sym(STR4, 1000), "gPokemonStoragePtr": sym(PTR, 4),
         "gPlayerPartyCount": sym(COUNT, 1), "sBoxCursorArea": sym(AREA, 1), "sBoxCursorPosition": sym(POS, 1),
         "sStorage.menuItems": sym(ITEMS, 64), "sChooseBoxMenu.curBox": sym(CHOOSE, 1)}
    lay = {"pc_menu": {"names_table": ROM_BASE + NAMES_TBL, "names": NAMES, "entries": 3},
           "main_menu_table": ROM_BASE + MAIN_TBL, "main_menu": MAIN,
           "areas": {"box": 0, "title": 2, "party": 1}, "cols": 6, "menu_entry": 8}
    return Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols=s,
                   mode_signatures={"overworld": CB_OVER, "pc_storage": CB_PSS},
                   layouts={"PCStorage": lay, "Storage": {"boxes": BOXES, "per_box": 30, "mon_size": 80}})


def pm(p, species=261, level=5, hp=20, name=None, dead=False, egg=False):
    return {"p": p, "sp": species, "lv": level, "hp": 0 if dead else hp, "nick": name or f"M{p}", "egg": egg}


class PcGame:
    """screen: over | pcmenu | msg1 | msg2 | main | pss; sub (in pss): browse | menu | chooser | lastmsg | yesno."""
    items_at, choose_at = ITEMS, CHOOSE

    def __init__(self, party, boxes=None, drop=()):
        self.ew, self.iw = bytearray(0x40000), bytearray(0x8000)
        self.party = list(party)
        self.boxes = [dict(b) for b in (boxes or [{} for _ in range(BOXES)])]     # slot -> mon dict
        self.cur_box, self.mode, self.hand, self.hand_from = 0, None, None, None
        self.screen, self.sub, self.cur, self.area, self.pos = "over", None, 0, 0, 0
        self.menu, self.chooser = [], 0
        self.log, self.bad, self.entries, self.drop = [], [], [], list(drop)
        self.kill_on_store = None                      # party index that faints the moment STORE is pressed (a race)
        self.sync()

    # -- RAM ---------------------------------------------------------------------------
    def _n_win(self):
        s = self.screen
        if s == "pcmenu":
            return 3, W_PC
        if s == "main":
            return 5, W_PC
        if s == "pss" and self.sub == "menu":
            return len(self.menu), W_MENU
        if s == "pss" and self.sub == "yesno":
            return 2, W_MENU
        return 1, W_MENU

    def sync(self):
        s = self.screen
        struct.pack_into("<II", self.iw, GMAIN - IW, 0, CB_PSS if s == "pss" else CB_OVER)
        self.iw[LOCK - IW] = 0 if s == "over" else 1
        for i in range(32):
            self.ew[GWIN - EW + 12 * i] = 0xFF
        n, win = self._n_win()
        vertical = s in ("pcmenu", "main") or (s == "pss" and self.sub in ("menu", "yesno"))
        if vertical:
            self.ew[GWIN - EW + 12 * win:GWIN - EW + 12 * win + 5] = bytes((0, 20, 5, 9, 2 * n))
        self.ew[SMENU - EW + 2:SMENU - EW + 6] = bytes((self.cur, 0, n - 1, win))
        text = {"pcmenu": "Berlioz's PC", "msg1": "Accessed SOMEONE'S PC.", "msg2": "POKéMON Storage System opened."}.get(s, "")
        self.ew[STR4 - EW:STR4 - EW + 120] = encode_text(text).ljust(120, b"\xff")
        self.ew[COUNT - EW] = len(self.party)
        struct.pack_into("<I", self.iw, PTR - IW, STORAGE)
        self.ew[STORAGE - EW] = self.cur_box
        self.ew[AREA - EW], self.ew[POS - EW] = self.area, self.pos
        self.ew[self.choose_at - EW] = self.chooser
        for k, t in enumerate(self.menu):
            struct.pack_into("<IBBBB", self.ew, self.items_at - EW + 8 * k, PTRS[t], k + 1, 0, 0, 0)

    # -- bridge --------------------------------------------------------------------------
    def advance(self, n):
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        self.log.append((k, self.screen, self.sub))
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
        self.bad.append(f"over {k}")

    def on_talk(self, k):                                       # dialogue that is not the PC menu
        if k == "B":
            self.screen = "over"
        else:
            self.bad.append(f"talk {k}")

    def on_pcmenu(self, k):
        if k in ("Down", "Up"):
            self.cur = max(0, min(2, self.cur + (1 if k == "Down" else -1)))
        elif k == "B":
            self.screen = "over"
        elif k == "A":
            if self.cur == 0:
                self.screen = "msg1"
            else:
                self.bad.append(f"pcmenu A {self.cur}")

    def on_msg1(self, k):
        if k == "A":
            self.screen = "msg2"
        elif k == "B":
            self.bad.append("msg1 B")

    def on_msg2(self, k):
        if k == "A":
            self.screen, self.cur = "main", 0

    def on_main(self, k):
        if k in ("Down", "Up"):
            self.cur = max(0, min(4, self.cur + (1 if k == "Down" else -1)))
        elif k == "B":
            self.screen, self.cur = "pcmenu", 0
        elif k == "A":
            t = MAIN[self.cur]
            if t in ("DEPOSIT POKéMON", "WITHDRAW POKéMON", "MOVE POKéMON"):
                self.screen, self.sub, self.mode = "pss", "browse", t.split()[0]
                self.area, self.pos = (1, 0) if self.mode == "DEPOSIT" else (0, 0)
            elif t == "SEE YA!":
                self.screen, self.cur = "pcmenu", 0
            else:
                self.bad.append(t)

    def on_pss(self, k):
        getattr(self, "pss_" + self.sub)(k)

    def pss_browse(self, k):
        if self.mode == "DEPOSIT":
            if k == "Down":
                self.pos = (self.pos + 1) % 7
            elif k == "Up":
                self.pos = (self.pos - 1) % 7
            elif k == "B":
                self.sub, self.cur = "yesno", 0
            elif k == "A" and self.pos < len(self.party):
                self.menu, self.sub, self.cur = ["STORE", "SUMMARY", "MARK", "RELEASE", "CANCEL"], "menu", 0
            return
        if self.area == 2:                                     # the box title
            if k in ("Left", "Right"):
                self.cur_box = (self.cur_box + (1 if k == "Right" else -1)) % BOXES
            elif k == "Down":
                self.area, self.pos = 0, 2
            elif k == "B":
                self.sub, self.cur = "yesno", 0
            return
        col, row = self.pos % 6, self.pos // 6
        if k == "Left" and col > 0:
            self.pos -= 1
        elif k == "Right" and col < 5:
            self.pos += 1
        elif k == "Down" and row < 4:
            self.pos += 6
        elif k == "Up":
            if row > 0:
                self.pos -= 6
            else:
                self.area, self.pos = 2, 0
        elif k == "B":
            self.sub, self.cur = "yesno", 0
        elif k == "A":
            there = self.pos in self.boxes[self.cur_box]
            if self.hand is not None and not there:
                self.menu = ["PLACE", "SUMMARY", "WITHDRAW", "MARK", "RELEASE", "CANCEL"]
            elif there and self.hand is None:
                first = {"WITHDRAW": "WITHDRAW", "MOVE": "MOVE"}.get(self.mode, "MOVE")
                self.menu = [first, "SUMMARY", "MARK", "RELEASE", "CANCEL"] if self.mode == "WITHDRAW" else \
                    ["MOVE", "SUMMARY", "WITHDRAW", "MARK", "RELEASE", "CANCEL"]
            else:
                return
            self.sub, self.cur = "menu", 0

    def pss_menu(self, k):
        n = len(self.menu)
        if k in ("Down", "Up"):
            self.cur = max(0, min(n - 1, self.cur + (1 if k == "Down" else -1)))
        elif k == "B":
            self.sub, self.menu = "browse", []
        elif k == "A":
            t = self.menu[self.cur]
            self.entries.append(t)
            self.sub, self.menu = "browse", []
            if t == "STORE":
                if self.kill_on_store is not None:
                    self.party[self.kill_on_store]["hp"] = 0
                alive = [m for i, m in enumerate(self.party) if i != self.pos and m["hp"] > 0 and not m.get("egg")]
                if not alive:                          # IsRemovingLastPartyMon: "That's your last POKéMON!"
                    self.sub = "lastmsg"
                else:
                    self.sub = "chooser"               # curBox keeps its last value (sDepositBoxId), not cur_box
            elif t == "WITHDRAW":
                mon = self.boxes[self.cur_box].pop(self.pos)
                self.party.append(mon)
            elif t == "MOVE":
                self.hand, self.hand_from = self.boxes[self.cur_box].pop(self.pos), (self.cur_box, self.pos)
            elif t == "PLACE":
                self.boxes[self.cur_box][self.pos] = self.hand
                self.hand = None
            elif t != "CANCEL":
                self.bad.append(t)

    def pss_chooser(self, k):
        if k == "Right":
            self.chooser = (self.chooser + 1) % BOXES
        elif k == "Left":
            self.chooser = (self.chooser - 1) % BOXES
        elif k == "B":
            self.sub = "browse"
        elif k == "A":
            box = self.boxes[self.chooser]
            slot = next(i for i in range(30) if i not in box)
            box[slot] = self.party.pop(self.pos)
            self.sub = "browse"

    def pss_lastmsg(self, k):
        if k in ("A", "B", "Up", "Down", "Left", "Right"):
            self.sub = "browse"

    def pss_yesno(self, k):
        if k in ("Down", "Up"):
            self.cur = 1 if k == "Down" else 0
        elif k == "B" or (k == "A" and self.cur == 1):
            self.screen, self.sub, self.cur = "main", None, 0
        elif k == "A":
            self.sub = "browse"

    # -- views ---------------------------------------------------------------------------
    @staticmethod
    def _mon(m):
        return NS(personality=m["p"], species=m["sp"], level=m["lv"], hp=m["hp"], max_hp=20, nickname=m["nick"],
                  is_egg=m.get("egg", False), held_item=m.get("item", 0), status=0)

    def storage_view(self):
        names = [f"BOX{i + 1}" for i in range(BOXES)]
        return {"current_box": self.cur_box, "boxes": [
            {"index": i, "name": names[i], "mons": [{"slot": s, "mon": self._mon(m)} for s, m in sorted(b.items())]}
            for i, b in enumerate(self.boxes)]}

    def state(self):
        return GameState(frame=0, mode="overworld" if self.screen == "over" else "dialogue", map_group=8, map_num=4,
                         x=10, y=2, party=[self._mon(m) for m in self.party])


def make_exec(g):
    ex = Executor(g, make_profile(), ROM, reader=lambda c, p: g.state())
    ex._read_pc = g.storage_view

    def reach(goal, s, res, confirm=False, **kw):
        g.screen, g.cur = "pcmenu", 0                           # travel, stand in front, interact: tested live
        g.sync()
        return None
    ex._reach_pc = reach
    return ex


def real_reach_exec(g, opens, reason="choice_prompt"):
    """An executor whose _reach_pc runs for real: in the Center, in front of the PC; interact opens ``opens``."""
    ex = make_exec(g)
    del ex._reach_pc
    ex._nav = lambda: NS(places=[{"map": "8.4", "kind": "pc", "tile": (10, 1)}])
    ex.world_cache = NS(get=lambda *a: None)
    ex._nurse_spot = lambda world, s, tile, held=None: ((10, 2), "up")

    def interact(face):
        g.screen, g.cur = opens, 0
        g.sync()
        return {"status": "interrupted", "reason": reason, "hint": "Which one will you access?"}
    ex.interact = interact
    return ex


def party3():
    return [pm(100, name="Hotwings"), pm(101, name="Poochyena"), pm(102, name="Wurmple")]


def a_entries(g):
    return g.entries


def clean(g):
    assert g.bad == [] and "RELEASE" not in g.entries and "SUMMARY" not in g.entries and "MARK" not in g.entries
    assert g.screen == "over"


# -- reaching the PC -------------------------------------------------------------------------------
def test_the_pc_menu_is_recognised_by_its_screen_not_its_text():
    g = PcGame(party3())
    r = real_reach_exec(g, "pcmenu").pc_deposit(2, 1)
    assert r["status"] == "done" and r["reason"] == "deposited"
    clean(g)


@pytest.mark.parametrize("stop", [{"two_trainers": True, "double": True}, {}, {"detour": True}])
def test_a_trainer_stop_on_the_way_to_the_pc_names_the_travel_to_call_first(stop):
    """The PC tools take no fight_trainers or detour_limit: a two-trainer stop's "call again with fight_trainers=True"
    is not passed on alone (calling the PC tool again stopped at the same tile); the hint names the walk that can."""
    g = PcGame(party3())
    ex = real_reach_exec(g, "pcmenu")
    ex._nav = lambda: NS(places=[{"map": "9.9", "kind": "pc", "tile": (1, 1)}])
    ex.travel_to = lambda target, **kw: {"status": "interrupted", "reason": "trainer_ahead",
                                   "hint": "call again with fight_trainers=True", **stop}
    r = ex.pc_deposit(2, 1)
    assert r["reason"] == "trainer_ahead" and "take no fight_trainers or detour_limit" in r["hint"]
    assert 'travel_to("pokemon_center", fight_trainers=True)' in r["hint"]
    assert 'travel_to("pokemon_center", detour_limit=None)' in r["hint"]
    assert r["resume"] == "walk there with travel_to first (see hint), then call the tool again"


def test_a_door_stop_on_the_way_to_the_pc_names_the_travel_that_can_try_it():
    """Review of a5d0b6b: the PC tools take no try_doors: the hint names travel_to."""
    from pipeline.exec.travel import TRY_DOORS
    g = PcGame(party3())
    ex = real_reach_exec(g, "pcmenu")
    ex._nav = lambda: NS(places=[{"map": "9.9", "kind": "pc", "tile": (1, 1)}])
    ex.travel_to = lambda target, **kw: {"status": "interrupted", "reason": "door_condition_unknown", "steps": 0,
                                         "doors": [{"map": "0.1", "at": [3, 3], "needs": ["flag 0x50 set"]}],
                                         "hint": "nothing was pressed: the way goes through the door at (3, 3) of map 0.1, "
                                                 "which opens only flag 0x50 set" + TRY_DOORS}
    r = ex.pc_deposit(2, 1)
    assert r["reason"] == "door_condition_unknown" and r["doors"]
    assert "Call again" not in r["hint"] and 'travel_to("pokemon_center", try_doors=True)' in r["hint"]
    assert r["resume"] == "walk there with travel_to first (see hint), then call the tool again"


def _away_from_the_center(g, ex, travel):
    """The player starts on map 9.9; the PC is on 8.4. ``travel(kw)`` answers the travel_to("pokemon_center") call."""
    from dataclasses import replace
    here = g.state
    g.state = lambda: replace(here(), map_group=9, map_num=9)
    ex._nav = lambda: NS(places=[{"map": "8.4", "kind": "pc", "tile": (10, 1)}])

    def travel_to(target, **kw):
        out = travel(kw)
        if out["status"] == "done":
            g.state = here
        return out
    ex.travel_to = travel_to


RISK = {"status": "interrupted", "reason": "encounter_at_risk", "steps": 0, "legs": [{"leg": 1}],
        "grass": {"note": "route-104 is unused"}, "hint": "no Poké Balls; call again with confirm=True",
        "resume": "call travel_to again with the same target and confirm=True to continue from here"}


def test_an_encounter_at_risk_on_the_way_to_the_pc_is_handed_back():
    g = PcGame(party3())
    ex = real_reach_exec(g, "pcmenu")
    calls = []
    _away_from_the_center(g, ex, lambda kw: calls.append(kw) or dict(RISK))
    r = ex.pc_deposit(2, 1)
    assert calls == [{"confirm": False}]
    assert (r["status"], r["reason"], r["hint"], r["grass"], r["legs"]) == \
        ("interrupted", "encounter_at_risk", RISK["hint"], RISK["grass"], RISK["legs"])
    assert r["resume"] == "call the tool again with confirm=True to continue from here"
    assert g.screen == "over" and g.entries == []                 # nothing pressed after the stop



def test_a_stale_world_graph_refuses_the_walk_to_the_pc_and_presses_nothing():
    g = PcGame(party3())
    ex = real_reach_exec(g, "pcmenu")
    calls = []
    _away_from_the_center(g, ex, lambda kw: calls.append(kw) or {"status": "done", "reason": "arrived", "steps": 3})
    ex._graph_stale = lambda: True
    r = ex.pc_deposit(2, 1)
    assert (r["status"], r["reason"]) == ("failed", "world_graph_stale") and "nuz extract" in r["hint"]
    assert calls == [] and g.entries == [] and g.screen == "over"

def test_a_blocked_way_to_the_pc_counts_the_steps_says_it_moved_and_promises_no_continue():
    """task-24 live, faults 8 and 9: bury walked ~30 tiles, said steps 0 and no moved, and "call again" met the same block."""
    g = PcGame(party3())
    ex = real_reach_exec(g, "pcmenu")
    blocked = {"status": "failed", "reason": "blocked", "steps": 30, "legs": [{"leg": 1}], "blocked": [[7, 6, "left"]],
               "hint": "object local id 15 at (7, 6) was in the way"}

    def travel(kw):
        from dataclasses import replace
        g.state = lambda: replace(here(), map_group=9, map_num=9, x=8, y=6)
        return dict(blocked)
    here = g.state
    _away_from_the_center(g, ex, travel)
    start = g.state()
    r = ex.pc_deposit(2, 1)
    assert (r["status"], r["reason"], r["steps"], r["blocked"]) == ("failed", "blocked", 30, [[7, 6, "left"]])
    assert r["moved"] == {"from": {"map": "9.9", "at": [start.x, start.y]}, "steps": 30, "to": {"map": "9.9", "at": [8, 6]}}
    assert r["hint"].startswith("object local id 15 at (7, 6) was in the way. Calling the tool again meets the same stop")
    assert "resume" not in r                                       # travel gives none: calling again meets it again
    assert g.entries == []


def test_after_a_trip_a_refused_or_done_pc_goal_counts_the_steps_and_says_where_the_player_stands():
    for refusal in (True, False):
        g = PcGame(party3())
        ex = real_reach_exec(g, "pcmenu")
        _away_from_the_center(g, ex, lambda kw: {"status": "done", "reason": "arrived", "steps": 12})
        start = g.state()
        if refusal:
            ex.interact = lambda face: {"status": "failed", "reason": "facing_unknown", "hint": "facing unread", "steps": 0}
        r = ex.pc_deposit(2, 1)
        end = g.state()
        assert r["moved"] == {"from": {"map": "9.9", "at": [start.x, start.y]}, "steps": 12,
                              "to": {"map": f"{end.map_group}.{end.map_num}", "at": [end.x, end.y]}}
        if refusal:
            assert (r["status"], r["reason"], r["steps"]) == ("failed", "facing_unknown", 12) and g.entries == []
        else:
            assert r["status"] == "done" and r["steps"] > 12          # the PC's presses, then the 12 tiles


def test_confirm_true_goes_on_to_the_pc():
    g = PcGame(party3())
    ex = real_reach_exec(g, "pcmenu")
    calls = []
    _away_from_the_center(g, ex, lambda kw: calls.append(kw) or {"status": "done", "reason": "arrived", "steps": 5})
    r = ex.pc_deposit(2, 1, confirm=True)
    assert calls == [{"confirm": True}] and r["status"] == "done" and r["reason"] == "deposited"
    clean(g)


def test_bury_bench_unbench_pass_confirm_to_the_pc_tool():
    g = PcGame(party3())
    ex = make_exec(g)
    seen = []
    ex.pc_deposit = lambda *a, **kw: seen.append(kw.get("confirm")) or {"status": "done"}
    ex.pc_withdraw = lambda *a, **kw: seen.append(kw.get("confirm")) or {"status": "done"}
    ex.bury(1, keep_item=True, confirm=True)
    ex.bench(2, confirm=True)
    ex.unbench(1, 1, confirm=True)
    ex.bury(1, keep_item=True)
    assert seen == [True, True, True, False]


def test_the_walk_to_the_pc_takes_no_detour_limit():
    """The PC tools have no detour_limit: inside a Center a detour stop would name an argument they cannot take."""
    g = PcGame(party3())
    ex = real_reach_exec(g, "pcmenu")
    ex._nurse_spot = lambda world, s, tile, held=None: ((10, 3), "up")
    calls = []
    ex.walk_to = lambda *a, **kw: calls.append((a, kw)) or {"status": "done", "reason": "arrived"}
    assert ex.pc_deposit(2, 1)["status"] == "done"
    assert calls == [((10, 3), {"confirm": True, "detour_limit": None})]


def shop_open_pc_exec(close):
    """The real _reach_pc with a shop's BUY list open; ``close(ex, shut)`` stands in for _close_shop (shut() closes it)."""
    g = PcGame(party3())
    ex = real_reach_exec(g, "pcmenu")
    opened, field = [True], g.state
    g.state = lambda: dataclasses.replace(field(), mode="unknown", screen="mart_list") if opened[0] else field()
    ex._close_shop = lambda s: close(ex, lambda: opened.__setitem__(0, False))
    return g, ex


def test_a_pc_tool_goes_on_in_the_same_call_from_an_open_shop():
    g, ex = shop_open_pc_exec(lambda ex, shut: shut() or True)
    r = ex.pc_deposit(2, 1)
    assert r["status"] == "done" and r["closed_shop"] is True, r
    clean(g)


def test_the_shops_b_count_for_a_pc_tool_too():
    def close(ex, shut):
        ex.mart_driver.presses += 2                 # the B's of _close_shop; the list still reads open after them
        return True
    g, ex = shop_open_pc_exec(close)
    r = ex.pc_deposit(2, 1)
    assert "the shop was closed with B" in r["hint"] and r["steps"] == 2, r


class HallOfFameGame(PcGame):
    """The PC menu with HALL OF FAME: 5 entries, as many as the storage main menu, in the same window."""

    def _n_win(self):
        return (5, W_PC) if self.screen == "pcmenu" else super()._n_win()

    def sync(self):
        super().sync()
        if self.screen == "main":                # the last message before it stays in gStringVar4
            self.ew[STR4 - EW:STR4 - EW + 120] = encode_text("POKéMON Storage System opened.").ljust(120, b"\xff")


@pytest.mark.parametrize("call", [lambda ex: ex.pc_deposit(2, 1), lambda ex: ex.pc_withdraw(1, 1), lambda ex: ex.pc_move(1, 1, 2)])
def test_a_pc_menu_as_long_as_the_storage_main_menu_works_for_every_mode(call):
    g = HallOfFameGame(party3(), [{0: pm(200, name="Taillow")}] + [{} for _ in range(BOXES - 1)])
    r = call(real_reach_exec(g, "pcmenu"))
    assert r["status"] == "done", r
    clean(g)


def test_the_storage_main_menu_is_never_taken_for_a_pc_menu_of_five():
    g = HallOfFameGame(party3())
    d = make_exec(g).pc_driver
    for screen, want in (("pcmenu", "pc_menu"), ("main", "pc_main")):
        g.screen = screen
        g.sync()
        assert d.pc_screen() == want
    g = HallOfFameGame(party3())
    r = real_reach_exec(g, "main").pc_deposit(2, 1)
    assert r["reason"] == "no_pc_menu" and r["closed"] is True and "A" not in [k for k, *_ in g.log]


def test_someone_elses_prompt_at_the_pc_is_left_alone():
    g = PcGame(party3())
    r = real_reach_exec(g, "talk").pc_deposit(2, 1)
    assert r["status"] == "failed" and r["reason"] == "no_pc_menu" and r["closed"] is False
    assert "choose (YES is 0)" in r["hint"] and g.log == []


def test_a_script_still_running_at_the_pc_is_left_alone():
    g = PcGame(party3())
    r = real_reach_exec(g, "talk", reason="step_budget").pc_deposit(2, 1)
    assert r["reason"] == "no_pc_menu" and r["closed"] is False and "advance_dialog" in r["hint"] and g.log == []


def test_a_reach_that_lands_on_the_storage_main_menu_closes_it_with_b():
    g = PcGame(party3())
    r = real_reach_exec(g, "main").pc_deposit(2, 1)
    assert r["reason"] == "no_pc_menu" and r["closed"] is True and [k for k, *_ in g.log] == ["B", "B"]
    clean(g)


# -- a PC whose only front tile is taken (round 2 live fault 10: Fallarbor Center, an NPC on (10,2)) -----------
def held_pc_exec(g, movement_type, leaves_after=None, walls=((9, 1), (11, 1), (10, 0))):
    """The Fallarbor Center: PC (10,1) walled on its other sides, so (10,2) is the only tile in front; the player at
    (10,4); object 4 (template ``movement_type``) on (10,2) until ``leaves_after`` frames have passed."""
    ex = real_reach_exec(g, "pcmenu")
    del ex._nurse_spot
    ex._nav = lambda: NS(places=[{"map": "8.4", "kind": "pc", "tile": {"x": 10, "y": 1}}])     # places.json's shape
    w, h = 14, 6
    gw = w + 15
    grid = [0] * (gw * (h + 14))
    for x, y in walls:
        grid[(y + 7) * gw + x + 7] = 1 << 10
    world = World(8, 4, w, h, grid, MapData(0, w, h, bytes(1024), bytes(1024)), set())
    world.map.objects = [ObjectEvent(local_id=4, graphics_id=20, x=10, y=2, elevation=0, script=0, flag_id=0,
                                     movement_type=movement_type)]
    ex.world_cache = NS(get=lambda *a: world)
    frames = [0]
    g.advance = lambda n: frames.__setitem__(0, frames[0] + n) or 0
    base = g.state
    g.state = lambda: dataclasses.replace(base(), y=4, objects=[] if leaves_after is not None and frames[0] >= leaves_after
                                          else [Obj(4, 10, 2, 0, 20, False)])
    ex.walks = []
    ex.walk_to = lambda *a, **kw: ex.walks.append(a) or {"status": "done", "reason": "reached", "steps": 2}
    return ex, frames


def test_a_pc_front_tile_held_by_an_object_that_never_moves_refuses_at_once():
    g = PcGame(party3())
    ex, frames = held_pc_exec(g, 8)            # MOVEMENT_TYPE_FACE_DOWN
    r = ex.pc_deposit(2, 1)
    assert r["status"] == "failed" and r["reason"] == "pc_blocked"
    assert r["blocked_by"] == {"local_id": 4, "at": [10, 2]}
    assert r["hint"].startswith("object local id 4 stands on (10,2), the only reachable tile in front of this PC; another "
                                "Center's PC: travel_to('<town> pokemon center'), then call again")
    assert frames == [0] and ex.walks == [] and g.log == []


def test_a_wanderer_on_the_pc_front_tile_is_waited_for_once_then_the_deposit_goes_on():
    g = PcGame(party3())
    ex, frames = held_pc_exec(g, 2, leaves_after=100)      # MOVEMENT_TYPE_WANDER_AROUND
    r = ex.pc_deposit(2, 1)
    assert r["status"] == "done" and r["reason"] == "deposited" and ex.walks == [(10, 2)]


def test_a_wanderer_that_stays_on_the_pc_front_tile_is_named_after_one_wait():
    g = PcGame(party3())
    ex, frames = held_pc_exec(g, 2)
    r = ex.pc_deposit(2, 1)
    assert r["reason"] == "pc_blocked" and r["blocked_by"] == {"local_id": 4, "at": [10, 2]}
    assert "still there after waiting 300 frames" in r["hint"]
    assert frames == [300] and ex.walks == [] and g.log == []


def test_a_held_front_tile_leaves_the_free_one_used_without_a_wait(monkeypatch):
    monkeypatch.setattr("pipeline.exec.field.HELD_WAIT", 4321)          # a wait no menu press would make
    g = PcGame(party3())
    ex, _ = held_pc_exec(g, 2, walls=((9, 1), (10, 0)))          # a wanderer on (10,2); (11,1) beside the PC is free
    waits = []
    g.advance = lambda n: waits.append(n) or 0
    r = ex.pc_deposit(2, 1)
    assert r["status"] == "done" and ex.walks == [(11, 1)] and 4321 not in waits


def test_an_object_with_no_template_on_the_front_tile_is_waited_for_once():
    g = PcGame(party3())
    ex, frames = held_pc_exec(g, 8)
    ex.world_cache.get().map.objects = []                             # not in the map's templates: it may move
    r = ex.pc_deposit(2, 1)
    assert r["reason"] == "pc_blocked" and frames == [300] and ex.walks == []


def test_a_pc_blocked_after_a_travel_carries_the_steps_and_where_the_player_stands():
    g = PcGame(party3())
    ex, frames = held_pc_exec(g, 8)
    _away_from_the_center(g, ex, lambda kw: {"status": "done", "reason": "arrived", "steps": 12})
    ex._nav = lambda: NS(places=[{"map": "8.4", "kind": "pc", "tile": {"x": 10, "y": 1}}])
    start = g.state()
    r = ex.pc_deposit(2, 1)
    end = g.state()
    assert (r["reason"], r["steps"]) == ("pc_blocked", 12)
    assert r["moved"] == {"from": {"map": "9.9", "at": [start.x, start.y]}, "steps": 12,
                          "to": {"map": f"{end.map_group}.{end.map_num}", "at": [end.x, end.y]}}

# -- pc_deposit ------------------------------------------------------------------------------------
def test_deposit_happy_path_is_verified_by_the_box_and_the_party():
    g = PcGame(party3())
    r = make_exec(g).pc_deposit(2, 1)
    assert r["status"] == "done" and r["reason"] == "deposited" and (r["box"], r["box_slot"]) == (1, 1)
    ev = r["pc_event"]
    assert ev["type"] == "pc_deposit" and ev["personality"] == 101 and ev["box"] == 1 and ev["slot"] == 1 \
        and ev["why"] == "manual" and ev["party_slot"] == 2
    assert [m["p"] for m in g.party] == [100, 102] and g.boxes[0][0]["p"] == 101
    assert g.entries == ["STORE"]
    clean(g)


def test_deposit_into_a_far_box_takes_the_shorter_way_round():
    g = PcGame(party3())
    r = make_exec(g).pc_deposit(3, 13)           # box 13 is 12 right or 2 left of box 1
    assert r["status"] == "done" and g.boxes[12][0]["p"] == 102
    assert [k for k, s, sub in g.log if sub == "chooser"].count("Left") == 2 and "Right" not in [k for k, s, sub in g.log if sub == "chooser"]
    clean(g)


def test_deposit_by_box_name_and_a_dropped_press_is_retried_once():
    g = PcGame(party3(), drop=["Right"])
    r = make_exec(g).pc_deposit(2, "box3")
    assert r["status"] == "done" and g.boxes[2][0]["p"] == 101
    clean(g)


def test_a_second_dropped_press_stops_with_menu_desync_and_closes_the_pc():
    g = PcGame(party3(), drop=["Down", "Down"])        # the party cursor never moves
    r = make_exec(g).pc_deposit(2, 3)
    assert r["status"] == "interrupted" and r["reason"] == "menu_desync"
    assert g.screen == "over" and g.bad == [] and "RELEASE" not in g.entries
    assert [m["p"] for m in g.party] == [100, 101, 102]        # nothing was deposited


@pytest.mark.parametrize("args,reason", [((0, 1), "bad_slot"), ((4, 1), "bad_slot"), ((2, 15), "bad_box"),
                                         ((2, "nope"), "bad_box")])
def test_deposit_refuses_before_pressing(args, reason):
    g = PcGame(party3())
    r = make_exec(g).pc_deposit(*args)
    assert r["status"] == "failed" and r["reason"] == reason and g.log == []


def test_deposit_refuses_a_full_box_and_the_only_pokemon():
    g = PcGame(party3(), boxes=[{i: pm(900 + i) for i in range(30)}] + [{} for _ in range(BOXES - 1)])
    assert make_exec(g).pc_deposit(2, 1)["reason"] == "box_full" and g.log == []
    g1 = PcGame([pm(100)])
    assert make_exec(g1).pc_deposit(1, 1)["reason"] == "last_pokemon" and g1.log == []


@pytest.mark.parametrize("party", [[pm(100), pm(101, dead=True)], [pm(100), pm(101, egg=True)],
                                   [pm(100), pm(101, dead=True), pm(102, egg=True)]])
def test_deposit_and_bench_refuse_the_last_living_non_egg_before_pressing(party):
    g = PcGame(party)
    ex = make_exec(g)
    for r in (ex.pc_deposit(1, 1), ex.bench(1, box=1)):
        assert r["status"] == "failed" and r["reason"] == "last_pokemon"
    assert g.log == [] and len(g.party) == len(party)


def test_bury_of_the_dead_one_works_while_a_living_one_stays():
    g = PcGame([pm(100), pm(101, dead=True)])
    assert make_exec(g).bury(2)["status"] == "done" and [m["p"] for m in g.party] == [100]


def test_bury_refused_when_the_others_are_dead_or_eggs():
    g = PcGame([pm(100, dead=True), pm(101, dead=True), pm(102, egg=True)])
    r = make_exec(g).bury(1)
    assert r["reason"] == "last_pokemon" and g.log == []


def test_a_last_pokemon_message_after_store_gets_b_never_a():
    g = PcGame([pm(100), pm(101)])
    g.kill_on_store = 1                                          # the game sees no other living member at STORE
    r = make_exec(g).pc_deposit(1, 1)                           # the stale chooser value already equals box 1
    assert r["status"] == "failed" and r["reason"] == "last_pokemon"
    assert not [k for k, sc, sub in g.log if sub in ("lastmsg", "chooser") and k == "A"]
    assert "B" in [k for k, sc, sub in g.log] and len(g.party) == 2 and all(not b for b in g.boxes)
    assert g.screen == "over"


def test_not_discovered_presses_nothing():
    g = PcGame(party3())
    ex = make_exec(g)
    del ex.profile.symbols["sStorage.menuItems"]
    r = ex.pc_deposit(2, 1)
    assert r["reason"] == "not_discovered" and "pc_storage" in r["hint"] and g.log == []


# -- pc_withdraw ----------------------------------------------------------------------------------
def test_withdraw_walks_to_the_box_and_slot_by_readbacks():
    boxes = [{} for _ in range(BOXES)]
    boxes[4] = {14: pm(200, name="Zig")}          # box 5, slot 15 (row 3, column 3)
    g = PcGame([pm(100)], boxes=boxes)
    r = make_exec(g).pc_withdraw(5, 15)
    assert r["status"] == "done" and r["reason"] == "withdrawn" and r["party_slot"] == 2
    ev = r["pc_event"]
    assert ev["type"] == "pc_withdraw" and ev["personality"] == 200 and ev["box"] == 5 and ev["slot"] == 15
    assert [m["p"] for m in g.party] == [100, 200] and g.boxes[4] == {}
    assert g.entries == ["WITHDRAW"]
    clean(g)


def shed_exec(g):
    """make_exec with Nincada (290) -> Shedinja (292) by EVO_LEVEL_SHEDINJA: Ninjask (291) and Shedinja share a personality."""
    from pipeline.rom.evo_methods import EVO_LEVEL_SHEDINJA
    ex = make_exec(g)
    ex._species_cache = {"290": {"evolutions": [{"method": EVO_LEVEL_SHEDINJA, "target": 292}]}}
    return ex


def test_deposit_and_withdraw_tell_ninjask_and_shedinja_apart_by_species():
    g = PcGame([pm(100), pm(7, species=291, name="Gale"), pm(7, species=292, name="Husk")])
    r = shed_exec(g).pc_deposit(3, 1)             # Gale, same personality, stays in the party
    assert (r["status"], r["reason"]) == ("done", "deposited") and g.boxes[0][0]["sp"] == 292
    boxes = [{} for _ in range(BOXES)]
    boxes[4] = {0: pm(7, species=291, name="Gale"), 1: pm(7, species=292, name="Husk")}
    g = PcGame([pm(100)], boxes=boxes)
    r = shed_exec(g).pc_withdraw(5, 2)            # Gale, same personality, stays in the box
    assert (r["status"], r["reason"], r["party_slot"]) == ("done", "withdrawn", 2) and g.party[1]["sp"] == 292


def test_withdraw_refuses_before_pressing():
    boxes = [{} for _ in range(BOXES)]
    boxes[0] = {0: pm(200)}
    g = PcGame([pm(100)], boxes=boxes)
    ex = make_exec(g)
    for args, reason in (((1, 2), "empty_slot"), ((1, 0), "bad_slot"), ((1, 31), "bad_slot"), ((15, 1), "bad_box")):
        assert ex.pc_withdraw(*args)["reason"] == reason
    full = PcGame([pm(i) for i in range(6)], boxes=boxes)
    assert make_exec(full).pc_withdraw(1, 1)["reason"] == "party_full"
    assert g.log == [] and full.log == []


# -- pc_move --------------------------------------------------------------------------------------
def test_move_picks_up_carries_across_boxes_and_places_in_the_first_free_slot():
    boxes = [{} for _ in range(BOXES)]
    boxes[0] = {7: pm(200, name="Zig")}
    boxes[4] = {0: pm(201)}
    g = PcGame([pm(100)], boxes=boxes)
    r = make_exec(g).pc_move(1, 8, 5)
    assert r["status"] == "done" and r["reason"] == "moved" and (r["box"], r["box_slot"]) == (5, 2)
    ev = r["pc_event"]
    assert ev["type"] == "pc_move" and ev["from_box"] == 1 and ev["from_slot"] == 8 and ev["box"] == 5 and ev["slot"] == 2
    assert g.boxes[0] == {} and g.boxes[4][1]["p"] == 200 and g.hand is None
    assert g.entries == ["MOVE", "PLACE"]
    clean(g)


def test_move_refuses_before_pressing():
    boxes = [{} for _ in range(BOXES)]
    boxes[0] = {0: pm(200)}
    boxes[1] = {i: pm(300 + i) for i in range(30)}
    g = PcGame([pm(100)], boxes=boxes)
    ex = make_exec(g)
    for args, reason in (((1, 1, 1), "same_box"), ((1, 2, 3), "empty_slot"), ((1, 1, 2), "box_full"),
                         ((1, 1, 15), "bad_box"), ((1, 40, 3), "bad_slot")):
        assert ex.pc_move(*args)["reason"] == reason
    assert g.log == []


# -- bury / bench / unbench ----------------------------------------------------------------------------
def test_bury_with_no_route_to_a_pc_says_the_death_is_recorded_and_to_bury_at_the_next_pc():
    g = PcGame([pm(100), pm(101, dead=True, name="Elpenor")])
    ex = real_reach_exec(g, "pcmenu")
    _away_from_the_center(g, ex, lambda kw: {"status": "failed", "reason": "no_path", "steps": 0,
                                             "hint": "no route in the world graph, even with every gate open"})
    r = ex.bury(2)
    assert (r["status"], r["reason"], r["goal"]["type"]) == ("failed", "no_pc_reachable", "bury")
    assert r["hint"].startswith("Elpenor's death is recorded; no Pokémon Center PC can be reached from here")
    assert "must not be sent out" in r["hint"] and "bury again at the next PC" in r["hint"]
    assert r["hint"].endswith("nothing was pressed") and g.log == [] and len(g.party) == 2


@pytest.mark.parametrize("extra", [{"no_exit": True}, {"blocked_by": [{"name": "Hiker", "at": [7, 6]}]}])
def test_bury_with_a_way_still_open_keeps_no_path_and_the_travel_hint(extra):
    g = PcGame([pm(100), pm(101, dead=True, name="Elpenor")])
    ex = real_reach_exec(g, "pcmenu")
    _away_from_the_center(g, ex, lambda kw: {"status": "failed", "reason": "no_path", "steps": 0,
                                             "hint": "walk_to an exit or talk to them", **extra})
    r = ex.bury(2)
    assert (r["reason"], r[next(iter(extra))]) == ("no_path", next(iter(extra.values())))
    assert r["hint"].startswith("Elpenor's death is recorded; it stays in the party and must not be sent out")
    assert "can be reached" not in r["hint"] and "The way to a PC: walk_to an exit or talk to them" in r["hint"]


def test_bury_goes_to_the_last_box_and_names_the_graveyard():
    g = PcGame([pm(100), pm(101, dead=True)])
    r = make_exec(g).bury(2)
    assert r["status"] == "done" and r["pc_event"]["box"] == 14 and r["pc_event"]["why"] == "bury"
    assert g.boxes[13][0]["p"] == 101 and r["goal"]["type"] == "bury"
    clean(g)


def _holder(*others):
    dead = pm(101, dead=True, name="Gone")
    dead["item"] = 13
    g = PcGame([*others, dead])
    ex = make_exec(g)
    ex._items_cache = {13: {"name": "Potion"}}
    return g, ex


def test_bury_refuses_a_holder_before_any_press():
    g, ex = _holder(pm(100))
    r = ex.bury(2)
    assert r["status"] == "failed" and r["reason"] == "holds_item" and r["held_item"] == "Potion"
    assert "take_item" in r["hint"] and "keep_item=True" in r["hint"]
    assert g.log == [] and [m["p"] for m in g.party] == [100, 101]


def test_bury_with_keep_item_buries_it_with_the_item():
    g, ex = _holder(pm(100))
    r = ex.bury(2, keep_item=True)
    assert r["status"] == "done" and r["held_item"] == "Potion"
    assert r["hint"].startswith("Gone held Potion: the item went to the graveyard box with it")
    assert g.boxes[13][0]["item"] == 13


def test_bury_of_a_holder_refused_for_another_reason_still_names_the_item():
    g, ex = _holder(pm(100, dead=True))
    r = ex.bury(2)
    assert r["reason"] == "last_pokemon" and r["held_item"] == "Potion" and g.log == []
    assert r["hint"].startswith("Gone holds Potion") and "keep_item" not in r["hint"]    # it cannot help here
    g, ex = _holder(pm(100, dead=True))
    r = ex.bury(2, keep_item=True)
    assert r["reason"] == "last_pokemon" and r["held_item"] == "Potion" and "keep_item" not in r["hint"]


def test_bury_of_one_holding_nothing_is_unchanged():
    r = make_exec(PcGame([pm(100), pm(102, dead=True)])).bury(2)
    assert r["status"] == "done" and "held_item" not in r


def test_bury_honours_a_named_graveyard_and_bench_skips_it():
    g = PcGame([pm(100), pm(101, dead=True), pm(102)])
    ex = make_exec(g)
    assert ex.bury(2, graveyard="BOX2")["pc_event"]["box"] == 2
    r = ex.bench(2, graveyard="BOX1")            # first box with room that is not the graveyard
    assert r["status"] == "done" and r["pc_event"]["box"] == 2 and r["pc_event"]["why"] == "bench"
    assert ex.bench(1, box=1, graveyard="BOX1")["reason"] == "graveyard_box"


def test_unbench_is_a_withdraw_with_its_own_why():
    boxes = [{} for _ in range(BOXES)]
    boxes[1] = {3: pm(200, level=30)}
    g = PcGame([pm(100)], boxes=boxes)
    r = make_exec(g).unbench(2, 4)
    assert r["status"] == "done" and r["pc_event"]["type"] == "pc_withdraw" and r["pc_event"]["why"] == "unbench"
    assert r["goal"]["type"] == "unbench"


def test_release_is_never_an_allowed_entry():
    g = PcGame(party3())
    d = PcDriver(g, make_profile(), ROM)
    g.screen, g.sub, g.menu = "pss", "menu", ["STORE", "SUMMARY", "MARK", "RELEASE", "CANCEL"]
    g.sync()
    with pytest.raises(MenuError) as e:
        d.mon_menu_pick("RELEASE", "release")
    assert e.value.reason == "entry_not_found" and g.log == []


# -- the rules -------------------------------------------------------------------------------------
def pc_storage(grave_mons=(), box1=()):
    boxes = [{"index": i, "name": f"BOX{i + 1}", "mons": []} for i in range(BOXES)]
    boxes[13]["mons"] = [{"slot": i, "mon": m} for i, m in enumerate(grave_mons)]
    boxes[0]["mons"] = [{"slot": i, "mon": m} for i, m in enumerate(box1)]
    return {"current_box": 0, "boxes": boxes}


def engine(env, storage, **rules):
    eng = make_engine(env, **rules)
    eng.pc_reader = lambda: storage
    return eng


def kill(eng, pers):
    eng.ledger.apply({"id": "e000001", "type": "death", "data": {"personality": pers}})


def test_last_living_refused(env):
    eng = engine(env, pc_storage())
    party = [mon(100, level=5), mon(101, level=5, hp=0)]
    kill(eng, 101)
    out = eng.check("pc_deposit", {"slot": 1, "box": 1}, st(party=party))
    assert out.startswith("rule_blocked") and "last living" in out
    # with a second living Pokémon it is fine
    assert eng.check("pc_deposit", {"slot": 1, "box": 1}, st(party=party + [mon(102)])) is None


def test_dead_goes_to_the_graveyard_only_and_living_never_does(env):
    eng = engine(env, pc_storage())
    kill(eng, 101)
    party = [mon(100), mon(101, hp=0), mon(102)]
    assert "bury" in eng.check("pc_deposit", {"slot": 2, "box": 1}, st(party=party))
    assert eng.check("pc_deposit", {"slot": 2, "box": 14}, st(party=party)) is None
    out = eng.check("pc_deposit", {"slot": 1, "box": 14}, st(party=party))
    assert "graveyard" in out and "alive" in out
    assert eng.check("bury", {"slot": 2}, st(party=party)) is None
    assert "alive" in eng.check("bury", {"slot": 1}, st(party=party))


def test_withdraw_dead_and_graveyard_move_out_refused(env):
    dead, live = mon(200, nick="Gone"), mon(201, nick="Fine")
    eng = engine(env, pc_storage(grave_mons=[dead], box1=[live, mon(202, nick="Hurt")]))
    kill(eng, 200)
    kill(eng, 202)
    state = st(party=[mon(100)])
    assert "graveyard" in eng.check("pc_withdraw", {"box": 14, "box_slot": 1}, state)      # nothing leaves it
    assert "dead" in eng.check("pc_withdraw", {"box": 1, "box_slot": 2}, state)           # a dead one elsewhere
    assert eng.check("pc_withdraw", {"box": 1, "box_slot": 1}, state) is None
    assert "graveyard" in eng.check("pc_move", {"from_box": 14, "from_slot": 1, "to_box": 1}, state)
    assert "alive" in eng.check("pc_move", {"from_box": 1, "from_slot": 1, "to_box": 14}, state)
    assert eng.check("pc_move", {"from_box": 1, "from_slot": 2, "to_box": 14}, state) is None
    assert "graveyard" in eng.check("pc_move", {"from_box": 1, "from_slot": 2, "to_box": 3}, state)
    assert eng.check("pc_move", {"from_box": 1, "from_slot": 1, "to_box": 3}, state) is None


def test_a_boxed_mon_at_zero_hp_is_dead_and_unknown_hp_is_not(env):
    """Expansion keeps a boxed Pokemon's damage: one at 0 HP is fainted, as in the party; HP None (no species
    record) never decides a death."""
    eng = engine(env, pc_storage(box1=[mon(200, hp=0), mon(201, hp=None)]))
    state = st(party=[mon(100)])
    assert "dead" in eng.check("pc_withdraw", {"box": 1, "box_slot": 1}, state)
    assert "dead" in eng.check("unbench", {"box": 1, "box_slot": 1}, state)
    assert eng.check("pc_withdraw", {"box": 1, "box_slot": 2}, state) is None


def test_a_named_graveyard_box_is_honoured(env):
    eng = engine(env, pc_storage(), pc={"graveyard_box": "BOX3"})
    kill(eng, 101)
    party = [mon(100), mon(101, hp=0)]
    assert eng.check("pc_deposit", {"slot": 2, "box": 3}, st(party=party)) is None
    assert eng.check("pc_deposit", {"slot": 2, "box": 14}, st(party=party)) is not None


def test_bench_needs_over_cap_or_a_forced_reason(env):
    eng = engine(env, pc_storage())                  # cap 15 at 0 badges
    party = [mon(100, level=20), mon(101, level=10)]
    assert eng.check("bench", {"slot": 1}, st(party=party)) is None
    out = eng.check("bench", {"slot": 2}, st(party=party))
    assert "over the level cap" in out and "force" in out
    assert "needs a reason" in eng.check("bench", {"slot": 2, "force": True}, st(party=party))
    assert eng.check("bench", {"slot": 2, "force": True, "reason": "box it for the story"}, st(party=party)) is None
    kill(eng, 101)
    assert "dead" in eng.check("bench", {"slot": 2, "force": True, "reason": "x"}, st(party=[mon(100), mon(101, level=20, hp=0)]))
    assert "graveyard" in eng.check("bench", {"slot": 1, "box": 14}, st(party=party))
    assert "last living" in eng.check("bench", {"slot": 1}, st(party=[mon(100, level=20)]))


def test_unbench_refused_when_the_boxed_level_is_unknown(env):
    """A boxed Pokemon of a species with no record has level None: unbench refuses rather than pass the cap."""
    eng = engine(env, pc_storage(box1=[mon(200, level=None)]))
    out = eng.check("unbench", {"box": 1, "box_slot": 1}, st(party=[mon(100)]))
    assert out and out.startswith("cap_unknown")


def test_unbench_refused_while_over_the_cap(env):
    eng = engine(env, pc_storage(box1=[mon(200, level=20), mon(201, level=14)]))
    state = st(party=[mon(100)])
    assert "over the level cap" in eng.check("unbench", {"box": 1, "box_slot": 1}, state)
    assert eng.check("unbench", {"box": 1, "box_slot": 2}, state) is None
    ids = iter(range(1, 99))
    emit = lambda *a, **k: f"e{next(ids):06d}"      # noqa: E731
    two = st(party=[mon(100)], badges=2)
    assert "over the level cap" in eng.check("unbench", {"box": 1, "box_slot": 1}, two)   # unconfirmed: still cap 15
    eng.after("walk_to", {}, {}, st(party=[mon(100)], badges=1), st(party=[mon(100)], badges=1), [], emit)
    assert eng.check("unbench", {"box": 1, "box_slot": 2}, st(party=[mon(100)], badges=1)) is None      # cap 19
    eng.after("walk_to", {}, {}, two, two, [], emit)                                     # the badges are confirmed
    assert eng.check("unbench", {"box": 1, "box_slot": 1}, two) is None                 # cap 24


def test_pc_withdraw_honours_the_level_cap_like_unbench(env):
    """pc_withdraw is no way round unbench's cap check: an over-cap or unknown-level boxed Pokemon stays boxed while
    the cap is known; caps off, or a cap that could not be read, still let an ordinary withdraw through."""
    box = pc_storage(box1=[mon(200, level=20), mon(201, level=14), mon(202, level=None)])
    eng = engine(env, box)                                          # cap 15 at 0 badges
    state = st(party=[mon(100)])
    out = eng.check("pc_withdraw", {"box": 1, "box_slot": 1}, state)
    assert out.startswith("rule_blocked") and "over the level cap 15" in out and "stays in the box" in out
    assert "stays benched" in eng.check("unbench", {"box": 1, "box_slot": 1}, state)
    assert eng.check("pc_withdraw", {"box": 1, "box_slot": 2}, state) is None
    assert eng.check("pc_withdraw", {"box": 1, "box_slot": 3}, state).startswith("cap_unknown")
    eng.cap = lambda badges, owned=None: None                                   # caps on, but the cap could not be read
    assert eng.check("pc_withdraw", {"box": 1, "box_slot": 1}, state) is None
    assert eng.check("unbench", {"box": 1, "box_slot": 1}, state).startswith("cap_unknown")
    off = engine(env, box, level_cap={"enabled": False})
    assert off.check("pc_withdraw", {"box": 1, "box_slot": 1}, state) is None
    assert off.check("pc_withdraw", {"box": 1, "box_slot": 3}, state) is None
    assert off.check("unbench", {"box": 1, "box_slot": 1}, state) is None


def test_pc_rules_pass_through_what_the_executor_refuses_and_need_a_readable_pc(env):
    eng = engine(env, pc_storage())
    assert eng.check("pc_deposit", {"slot": 9, "box": 1}, st(party=[mon(100)])) is None
    assert eng.check("pc_withdraw", {"box": 1, "box_slot": 5}, st(party=[mon(100)])) is None
    nope = make_engine(env)
    assert "cannot be read" in nope.check("pc_deposit", {"slot": 1, "box": 1}, st(party=[mon(100), mon(101)]))


def test_rules_fail_closed_when_the_party_or_the_box_cannot_be_read(env):
    bad = {"bad_checksum": True}
    eng = engine(env, pc_storage(box1=[bad]))
    calls = [("bury", {"slot": 1}), ("bench", {"slot": 1}), ("pc_deposit", {"slot": 1, "box": 1}),
             ("use_item", {"item": "Rare Candy", "slot": 1}), ("give_item", {"item": "Potion", "slot": 1}),
             ("take_item", {"slot": 1})]
    for tool, args in calls:
        for state in (None, st(party=[bad, mon(101)])):
            out = eng.check(tool, args, state)
            assert out and out.startswith("rule_check_failed"), (tool, state, out)
    for tool, args in (("pc_withdraw", {"box": 1, "box_slot": 1}), ("unbench", {"box": 1, "box_slot": 1}),
                       ("pc_move", {"from_box": 1, "from_slot": 1, "to_box": 3})):
        assert eng.check(tool, args, st(party=[mon(100)])).startswith("rule_check_failed"), tool
        assert eng.check(tool, args, None).startswith("rule_check_failed"), tool
    # a readable slot beside a bad one, and tools with no slot, still pass
    assert eng.check("give_item", {"item": "Potion", "slot": 2}, st(party=[bad, mon(101)])) is None
    assert eng.check("use_repel", {}, None) is None


def test_forced_bench_is_logged_and_a_withdrawal_is_not_a_gift(env):
    eng = engine(env, pc_storage())
    sink = Sink()
    party = [mon(100, level=5), mon(101, level=5)]
    out = {"status": "done", "pc_event": {"type": "pc_deposit", "personality": 101, "species": 1}}
    eng.after("bench", {"slot": 2, "force": True, "reason": "story"}, out, st(party=party), st(party=party[:1]), [], sink)
    notes = sink.of("rule_note")
    assert notes and notes[0][1]["note"] == "bench_forced" and notes[0][1]["reason"] == "story"
    sink2 = Sink()
    eng.after("pc_withdraw", {}, {"status": "done"}, st(party=party[:1]), st(party=party), [], sink2)
    assert "gift" not in sink2.types()


# -- stale heap addresses stop with not_discovered -------------------------------------------------
def test_a_moved_menu_list_stops_not_discovered_and_closes_the_pc():
    g = PcGame(party3())
    ex = make_exec(g)
    ex.profile.symbols["sStorage.menuItems"] = sym(ITEMS + 0x400, 64)       # the list is no longer there
    r = ex.pc_deposit(2, 1)
    assert r["status"] == "failed" and r["reason"] == "not_discovered" and "--only pc_storage" in r["hint"]
    assert g.screen == "over" and g.entries == [] and g.bad == [] and len(g.party) == 3


def test_a_moved_chooser_byte_stops_not_discovered():
    g = PcGame(party3())
    ex = make_exec(g)
    ex.profile.symbols["sChooseBoxMenu.curBox"] = sym(CHOOSE + 0x400, 1)    # reads 0 and never follows Right
    r = ex.pc_deposit(2, 3)
    assert r["status"] == "failed" and r["reason"] == "not_discovered" and "--only pc_storage" in r["hint"]
    assert g.screen == "over" and len(g.party) == 3 and all(not b for b in g.boxes)


def test_a_pc_goal_clears_stale_evolution_answers_like_every_field_goal():
    # one goal runner for menus, mart and PC: a goal from the overworld drops a battle's stale evolution scene and an
    # abandoned use_item's allow_evolution, so neither can answer a later learn-move or evolution prompt
    g = PcGame(party3())
    ex = make_exec(g)
    ex._battle = NS(_evo={"cb2": 1, "nick": "M1"})
    ex._learn_allow_evo = False
    assert ex.pc_deposit(2, 1)["status"] == "done"
    assert ex._battle._evo is None and ex._learn_allow_evo is True


def test_engine_and_pc_share_one_box_look_up():
    from pipeline.exec import pc as pc_mod
    from pipeline.nuzlocke import engine as eng_mod
    from pipeline.state.storage import box_index
    assert eng_mod.box_index is box_index and pc_mod.box_index is box_index
    st = {"boxes": [{"index": 0, "name": "BOX 1"}, {"index": 1, "name": "Graves"}, {"index": 2, "name": "graves "}]}
    assert box_index(st, 2) == 1 and box_index(st, " 3") == 2 and box_index(st, "box  1") == 0
    assert box_index(st, "graves") is None and box_index(st, True) is None and box_index(st, 4) is None


def test_interacts_refusals_pass_through_with_their_own_hint():
    for reason in ("door_ahead", "facing_unknown", "tiles_unread"):
        g = PcGame(party3())
        ex = real_reach_exec(g, "over")
        ex.interact = lambda face, reason=reason: {"status": "failed", "reason": reason, "hint": f"{reason} hint"}
        r = ex.pc_deposit(2, 1)
        assert (r["status"], r["reason"], r["hint"]) == ("failed", reason, f"{reason} hint") and g.entries == []


def test_the_pc_tools_pass_travels_stop_through_whole():
    """Final review (world 1, rest 3): the PC tools said "call the tool again" at a ride, a step trigger, a door."""
    from tests.test_mart import TRIP_STOPS

    for stop, resume, key in TRIP_STOPS:
        g = PcGame(party3())
        ex = real_reach_exec(g, "pcmenu")
        _away_from_the_center(g, ex, lambda kw, stop=stop: dict(stop))
        r = ex.pc_deposit(2, 1)
        assert r["reason"] == stop["reason"] and r.get("resume") == resume and g.entries == [], r
        assert key is None or r[key] == stop[key]
        assert "travel_to again with the same target" not in r["hint"]


def test_heal_at_center_passes_travels_stop_through_whole():
    from tests.test_field import two_center_sim
    from tests.test_mart import TRIP_STOPS

    for stop, resume, key in TRIP_STOPS:
        sim = two_center_sim([{"map": "0.5", "steps": 12, "trainers_on_path": []}])
        sim.travel_to = lambda t, stop=stop, **kw: dict(stop)
        r = sim.heal_at_center()
        assert r["reason"] == stop["reason"] and r.get("resume") == (resume and resume.replace(
            "the tool", "heal_at_center")) and sim.interacts == [], r
        assert key is None or r[key] == stop[key]
        assert "travel_to again with the same target" not in r["hint"]


# -- the box screen's struct is a heap block: sStorage pointer + layouts.PCStorage offsets --------------------
SSTORAGE, MENU_OFF, CHOOSE_OFF = IW + 0x49C4, 2928, 7544


class HeapGame(PcGame):
    """The struct lives at ``heap``; sStorage points at it while the box screen is open and is NULLed when it is
    freed. ``bad(game)`` may answer another pointer value. Nothing is at the fixed ITEMS / CHOOSE addresses."""

    def __init__(self, heap, bad=lambda g: None):
        self.heap, self.bad_ptr = heap, bad
        self.items_at, self.choose_at = heap + MENU_OFF, heap + CHOOSE_OFF
        super().__init__(party3())

    def sync(self):
        super().sync()
        v = self.bad_ptr(self)
        struct.pack_into("<I", self.iw, SSTORAGE - IW, (self.heap if self.screen == "pss" else 0) if v is None else v)


def heap_exec(g):
    ex = make_exec(g)
    ex.profile.symbols["sStorage"] = sym(SSTORAGE)
    ex.profile.layouts["PCStorage"].update(menu_items=MENU_OFF, chooser_box=CHOOSE_OFF)
    return ex


@pytest.mark.parametrize("heap", [EW + 0x2000, EW + 0x30000])
def test_menu_and_chooser_are_read_through_the_pointer_wherever_the_struct_sits(heap):
    g = HeapGame(heap)
    ex = heap_exec(g)
    assert ex.pc_deposit(2, 3)["reason"] == "deposited" and g.boxes[2][0]["p"] == 101
    assert ex.pc_withdraw(3, 1)["reason"] == "withdrawn" and g.entries == ["STORE", "WITHDRAW"]
    clean(g)


def _unpicked(g, r):
    assert r["status"] != "done" and g.entries == [] and g.bad == [] and len(g.party) == 3 and g.screen == "over"
    assert [k for k, screen, _ in g.log if screen == "pss" and k not in ("A", "B", "Down", "Up")] == []
    assert sum(k == "A" and screen == "pss" for k, screen, _ in g.log) == 1        # only the A that opens the menu


@pytest.mark.parametrize("ptr", [0, IW, EW + 0x40000 - 100, 0x08000000])
def test_a_null_or_out_of_range_pointer_picks_nothing(ptr):
    g = HeapGame(EW + 0x2000, bad=lambda g: ptr)
    r = heap_exec(g).pc_deposit(2, 3)
    assert r["reason"] == "menu_desync" and f"sStorage reads 0x{ptr:08X}" in r["hint"]
    _unpicked(g, r)


def test_a_struct_without_a_decodable_menu_is_not_discovered():
    g = HeapGame(EW + 0x2000, bad=lambda g: EW + 0x30000)
    r = heap_exec(g).pc_deposit(2, 3)
    assert r["status"] == "failed" and r["reason"] == "not_discovered"
    _unpicked(g, r)


def test_a_struct_freed_before_the_chooser_is_read_presses_no_arrow_and_no_a():
    g = HeapGame(EW + 0x2000, bad=lambda g: 0 if g.sub == "chooser" else None)
    r = heap_exec(g).pc_deposit(2, 3)
    assert r["status"] != "done" and r["reason"] == "menu_desync" and g.entries == ["STORE"] and len(g.party) == 3
    assert not any(k in ("Left", "Right") for k, _, _ in g.log) and all(not b for b in g.boxes)


def test_the_bad_pointer_hint_does_not_deny_an_open_box_screen():
    r = heap_exec(HeapGame(EW + 0x2000, bad=lambda g: 0)).pc_deposit(2, 3)
    assert "no box screen is open" not in r["hint"]


class _Reads:
    def __init__(self):
        self.at = []

    def read(self, a, n):
        self.at.append(a)
        return bytes(n)


@pytest.mark.parametrize("rom_id", ["seaglass-3.0-b9f4d332", "emerald-us-f3ae0881"])
@pytest.mark.parametrize("pointer_only", [False, True])
def test_a_profile_without_pointer_and_offsets_reads_the_fixed_addresses(rom_id, pointer_only):
    from pipeline.rom.profile import load_profile
    p = load_profile(rom_id)
    assert "sStorage" not in p.symbols
    if pointer_only:                          # a pointer with no offsets (pret symbols alone) is not used
        p.symbols["sStorage"] = sym(SSTORAGE)
    c = _Reads()
    d = PcDriver(c, p, ROM)
    d.chooser(), d.item_texts(5)
    assert c.at == [p.symbols["sChooseBoxMenu.curBox"].addr, p.symbols["sStorage.menuItems"].addr]


def test_the_hns_profile_holds_the_offsets_of_its_struct():
    from pipeline.rom.profile import load_profile
    p = load_profile("pokemon-hns-79ee6df0")       # offsetof in the hack's own pokemon_storage_system.c
    lay = p.layouts["PCStorage"]
    assert (lay["menu_items"], lay["chooser_box"]) == (MENU_OFF, CHOOSE_OFF) and p.symbols["sStorage"].addr == 0x020349C4
