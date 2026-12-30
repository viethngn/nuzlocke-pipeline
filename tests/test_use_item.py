"""use_item / use_repel against the simulated field-menu game of tests/test_menus.py, plus the rules."""
import asyncio
import json
import struct
from contextlib import nullcontext
from types import SimpleNamespace as NS

import pytest

import pipeline.battle.actor as actor_mod
from pipeline.battle.actor import BattleActor
from pipeline.exec.executor import Executor
from pipeline.rom.charmap import encode_text
from pipeline.state.reader import GameState
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests import test_menus as tm
from tests.helpers import fake_battle as fb
from tests.helpers.mon_builder import build_party_mon
from tests.test_menus import (BAGPOS, CB_BAG, CB_OVER, CB_PARTY, EW, GWIN, SMENU, START_TBL, STRINGS, SUB_TBL, VAR4,
                              Game, make_profile, sym)

CTX_TBL, CTX_LIST, LITERALS = 0x2400, EW + 0x1E044, 0x3000
CTX_TEXTS = ["USE", "TOSS", "REGISTER", "GIVE", "CANCEL", "", "CHECK TAG", "WALK"]  # 5: ACTION_DUMMY {"", NULL}
DUMMY, WALK = 5, 7              # WALK runs USE's function (item_menu.c sItemMenuActions: ItemMenu_UseOutOfBattle)
# item_menu.c OpenContextMenu: Items / Key Items copy their list into the bag's buffer (after its pointer); TM/HM, Poké
# Balls and Berries point at a const ROM list, the buffer untouched
CTX_LISTS = {"Items": [0, 3, 1, 4], "Key Items": [0, 2, DUMMY, 4], "TM/HM": [0, 3, DUMMY, 4],
             "Poké Balls": [3, DUMMY, 1, 4], "Berries": [6, DUMMY, 0, 3, 1, 4]}
CTX_ROM = {"TM/HM": 0x2500, "Poké Balls": 0x2508, "Berries": 0x2510}
CB_EVO, CB_FORGET = 0x0807F001, 0x0807F101
BTEXT, BCTRL, BACT, BMOV = EW + 0x3D000, EW + 0x3D200, EW + 0x3D210, EW + 0x3D211   # the battle-screen reader's symbols
PARTY, BMONS, FORGET = EW + 0x24000, EW + 0x25000, EW + 0x26000                     # what the battle actor reads
ITEMS = {
    28: {"id": 28, "name": "Potion", "pocket": "Items", "field_use": 1, "importance": 0},
    43: {"id": 43, "name": "Antidote", "pocket": "Items", "field_use": 1, "importance": 0},
    102: {"id": 102, "name": "Rare Candy", "pocket": "Items", "field_use": 1, "importance": 0},
    211: {"id": 211, "name": "Fire Stone", "pocket": "Items", "field_use": 1, "importance": 0},
    114: {"id": 114, "name": "Repel", "pocket": "Items", "field_use": 4, "importance": 0},
    289: {"id": 289, "name": "TM01", "pocket": "TM/HM", "field_use": 1, "importance": 0},
    293: {"id": 293, "name": "TM05", "pocket": "TM/HM", "field_use": 1, "importance": 0, "move": 5, "tm_move_name": "Roar"},
    298: {"id": 298, "name": "TM10", "pocket": "TM/HM", "field_use": 1, "importance": 0, "move": 10, "tm_move_name": "Hidden Power"},
    49: {"id": 49, "name": "Ether", "pocket": "Items", "field_use": 5, "importance": 0},
    71: {"id": 71, "name": "Pp Up", "pocket": "Items", "field_use": 1, "importance": 0},      # as Heart & Soul spells it
    72: {"id": 72, "name": "PP MAX", "pocket": "Items", "field_use": 1, "importance": 0},     # as Emerald does
    33: {"id": 33, "name": "Revive", "pocket": "Items", "field_use": 1, "importance": 0},
    9: {"id": 9, "name": "Orange Mail", "pocket": "Items", "importance": 0},
}


def make_rom() -> RomImage:
    base = tm.make_rom()
    rom = bytearray(base.bytes_at(ROM_BASE, len(base)))
    pos = 0x1800
    for i, t in enumerate(CTX_TEXTS):
        raw = encode_text(t)
        pos += 4
        rom[pos:pos + len(raw)] = raw
        func = 0 if i == DUMMY else ROM_BASE + 0x100 + 2 * (0 if i == WALK else i) + 1
        struct.pack_into("<II", rom, CTX_TBL + 8 * i, ROM_BASE + pos, func)
        pos += len(raw)
    for pocket, at in CTX_ROM.items():
        rom[at:at + len(CTX_LISTS[pocket])] = bytes(CTX_LISTS[pocket])
    struct.pack_into("<6I", rom, LITERALS, ROM_BASE + START_TBL, ROM_BASE + SUB_TBL, ROM_BASE + CTX_TBL,
                     *(ROM_BASE + a for a in CTX_ROM.values()))
    return RomImage.from_bytes(bytes(rom))


class UseGame(Game):
    """Adds the bag item menu (USE/GIVE/TOSS/CANCEL), the party 'use on which?' screen, an evolution scene and
    a move-learn prompt on top of Game."""

    def __init__(self, mons=None, bag=None, **kw):
        super().__init__(held=(0, 0), bag=bag or {0: [28]}, **kw)
        self.party = mons or [dict(p=0x1000 + i, held=0, hp=10, mx=20, status=0, level=5, species=255,
                                   moves=[33, 0, 0, 0], pp=[10, 0, 0, 0]) for i in range(2)]
        self.ctx_ids, self.item, self.evo_t, self.learn = [0, 3, 1, 4], None, 0, False
        self.cfg = {}                                        # per-test behaviour switches
        self.btext = ""                                      # gDisplayedStringBattle (stale from a battle, or the scene's)
        self.fcur = 0                                        # gMoveForgetCursor
        self.fq = None                                       # the party menu's own learn question: its stage
        self.stoppable = False                               # the evolution scene's canStopEvo (Rare Candy TRUE, stones FALSE)
        self.sync()

    def sync(self):
        super().sync()
        if not hasattr(self, "item"):
            return
        s = self.screen
        cb2 = {"ctx": CB_BAG, "puse": CB_PARTY, "pp": CB_PARTY, "yn": CB_PARTY, "evo": CB_EVO, "forget": CB_FORGET}.get(s)
        if cb2:
            struct.pack_into("<II", self.iw, tm.GMAIN - tm.IW, 0, cb2)
            self.iw[tm.LOCK - tm.IW] = 1
        if s == "ctx":
            ids, pocket = self.ctx_list(), self.ctx_pocket()
            self.ew[GWIN - EW + 12 * 6] = 0
            self.ew[GWIN - EW + 12 * 6 + 4] = 4
            self.ew[SMENU - EW + 2:SMENU - EW + 6] = bytes((self.cur, 0, len(ids) - 1, 6))
            if pocket in CTX_ROM:
                struct.pack_into("<I", self.ew, CTX_LIST - 4 - EW, ROM_BASE + CTX_ROM[pocket])
            else:
                struct.pack_into("<I", self.ew, CTX_LIST - 4 - EW, CTX_LIST)
                self.ew[CTX_LIST - EW:CTX_LIST - EW + 4] = bytes(ids)
            self.ew[CTX_LIST + 4 - EW] = len(ids)
        elif s in ("puse", "evo"):
            self.ew[GWIN - EW + 12 * 8:GWIN - EW + 12 * 8 + 5] = bytes((2, 1, 17, 21, 2))
            self.ew[tm.SMENU - EW + 2:tm.SMENU - EW + 6] = bytes((0, 0, 1, 8))
            self.ew[tm.PARTY_CUR - EW] = self.pcur
        elif s == "yn":                                      # a YES/NO box over the party screen, cursor on YES
            self.ew[GWIN - EW + 12 * 10:GWIN - EW + 12 * 10 + 5] = bytes((2, 21, 15, 6, 4))
            self.ew[tm.SMENU - EW + 2:tm.SMENU - EW + 6] = bytes((0, 0, 1, 10))
            self.ew[tm.PARTY_CUR - EW] = self.pcur
        elif s == "pp":                                      # the move list: one entry per known move, 8 tiles high
            n = sum(1 for mv in self.party[self.pcur]["moves"] if mv)
            self.ew[GWIN - EW + 12 * 9:GWIN - EW + 12 * 9 + 5] = bytes((2, 19, 11, 10, 8))
            self.ew[tm.SMENU - EW + 2:tm.SMENU - EW + 6] = bytes((self.pp_cursor, 0, n - 1, 9))
        self.ew[VAR4 - EW:VAR4 - EW + 200] = encode_text(self.msg).ljust(200, b"\xff")
        self.ew[BTEXT - EW:BTEXT - EW + 200] = encode_text(self.btext).ljust(200, b"\xff")
        self.ew[FORGET - EW] = self.fcur                     # the summary screen's cursor, found by calibration
        raw = b"".join(build_party_mon(layout="expansion", personality=m["p"], nickname=f"M{i}", species=m["species"],
                                       moves=m["moves"], pp=m["pp"], hp=m["hp"], max_hp=m["mx"], level=m["level"])
                       for i, m in enumerate(self.party))
        self.ew[PARTY - EW:PARTY - EW + len(raw)] = raw

    def advance(self, n):
        if self.screen == "evo":
            self.evo_t += n
            if self.evo_t >= 150 and "is evolving" in self.msg:
                self.msg = "Congratulations! Your M0 evolved into Y!"
        self.sync()
        return 0

    # the bag: A on an item opens the item menu
    def on_bag(self, k):
        if self.gives or self.pending is not None:
            return super().on_bag(k)
        n = len(self.bag.get(self.pocket, []))
        if k == "A" and self.bcur < n:
            self.item, self.screen, self.cur = self.bag[self.pocket][self.bcur], "ctx", 0
        else:
            super().on_bag(k)

    def ctx_pocket(self):
        return ITEMS[self.item]["pocket"]

    def ctx_list(self):
        pocket = self.ctx_pocket()
        return self.ctx_ids if pocket == "Items" else CTX_LISTS[pocket]

    def on_ctx(self, k):
        ids = self.ctx_list()
        n, c = len(ids), self.cur
        # item_menu.c Task_ItemContext_MultipleRows: a 2-column grid; a press toward a blank cell does nothing
        to = {"Up": c - 2, "Down": c + 2 if c < n - 2 else -1, "Left": c - 1 if c & 1 else -1,
              "Right": c + 1 if not c & 1 else -1}.get(k)
        if k == "B":
            self.screen = "bag"
        elif to is not None:
            self.cur = to if 0 <= to < n and ids[to] != DUMMY else c
        elif k == "A":
            if CTX_TEXTS[ids[self.cur]] != "USE":
                self.bad.append(f"ctx {self.cur}")
                return
            rec = ITEMS[self.item]
            if rec["field_use"] == 4:
                self.use_up()
                self.msg, self.screen = "Used the Repel.", "bag"
            else:
                self.screen, self.pcur, self.msg = "puse", 0, "Use on which Pokémon?"

    def use_up(self):
        self.bag[self.pocket].remove(self.item)
        self.bcur = 0

    def on_puse(self, k):
        if self.fq:
            return self.field_learn(k)
        slots = list(range(len(self.party))) + [7]
        if k in ("Down", "Up"):
            self.pcur = slots[(slots.index(self.pcur) + (1 if k == "Down" else -1)) % len(slots)]
        elif k == "B":
            self.screen, self.msg = "bag", ""
        elif k == "A":
            if self.pcur == 7:
                self.bad.append("puse cancel")
                return
            m, it = self.party[self.pcur], ITEMS[self.item]["name"]
            if it == "Potion":
                m["hp"] = min(m["mx"], m["hp"] + 20)
                self.msg = "Hp was restored."
            elif it == "Antidote":
                m["status"] = 0
                self.msg = "Cured."
            elif it == "Rare Candy":
                m["level"] += 1
                self.msg = "grew to Lv. %d!" % m["level"]
                if self.learn and self.cfg.get("field_q"):  # the party menu's question, at its YES/NO
                    self.screen, self.fq = "yn", "q"
                    self.msg = ("M0 wants to learn the move Ember. However, M0 already knows four moves. "
                                "Should a move be deleted and replaced with Ember?")
                    return
                if self.cfg.get("candy_evolves"):           # party_menu.c: the candy is used up, then the scene
                    self.use_up()
                    self.screen, self.evo_t, self.evo_species, self.msg = "evo", 0, 256, "M0 is evolving!"
                    self.stoppable = True
                    return
                if self.learn:
                    self.msg = "M0 is trying to learn Ember. But M0 can't learn more than four moves. Delete a move to make room for Ember?"
                    return
            elif it == "Fire Stone":
                self.screen, self.evo_t, self.evo_species, self.msg = "evo", 0, 256, "M0 is evolving!"
                return
            elif ITEMS[self.item]["pocket"] == "TM/HM":
                if self.learn:                               # the real 3-page string, all in gStringVar4 on page 1
                    self.msg = ("M0 wants to learn the move Roar. However, M0 already knows four moves. "
                                "Should a move be deleted and replaced with Roar?")
                    return
                m["moves"][1] = ITEMS[self.item].get("move", 7)
                self.msg = "M0 learned Fire Punch!"
            elif it in ("Ether", "Pp Up", "PP MAX"):
                self.step_pp, self.pp_cursor = True, 0
                self.msg = "Restore PP of which move?"
                self.screen = "pp"
                return
            self.use_up()

    def on_yn(self, k):
        if self.fq == "q" and k == "A":
            self.screen, self.msg, self.fq = "puse", "Which move should be forgotten?", "which"
        elif self.fq == "q" and k == "B":
            self.msg, self.fq = "Stop trying to teach Ember?", "stop"
        elif self.fq == "stop" and k == "A":
            self.screen, self.msg, self.fq = "puse", "M0 did not learn Ember.", "texts"
        else:
            self.bad.append(f"yn {k}")

    def field_learn(self, k):
        """The party menu after its learn question: A on "Which move...?" opens the forget screen; A or B turns the
        result pages; the last one tries the next move, then the evolution (party_menu.c PartyMenuTryEvolution).
        The move is written only once the Poof text's last page ("And...") is pressed (Task_PartyMenuReplaceMove)."""
        if self.fq == "which" and k == "A":
            self.screen, self.fcur = "forget", 0
        elif self.fq == "texts" and k in ("A", "B"):
            if self.msg == "And...":
                self.party[self.pcur]["moves"][self.fslot] = 7
            nxt = {"poof": "M0 forgot Tackle.", "forgot": "And...", "and...": "M0 learned Fire Punch!"}
            self.msg = next((v for w, v in nxt.items() if w in self.msg.lower()), None)
            if self.msg is None:
                self.fq = None
                if self.cfg.get("candy_evo"):
                    self.screen, self.evo_t, self.evo_species, self.msg = "evo", 0, 256, "M0 is evolving!"
                else:
                    self.screen, self.msg = "bag", ""
        else:
            self.bad.append(f"party {k} at {self.fq}")

    def on_pp(self, k):
        if k == "A":
            m, it = self.party[self.pcur], ITEMS[self.item]["name"]
            if it != "Ether":
                m.setdefault("ups", [0] * 4)[self.pp_cursor] = 3 if it == "PP MAX" else m["ups"][self.pp_cursor] + 1
            m["pp"][self.pp_cursor] += 10
            self.use_up()
            self.screen, self.msg = "puse", "PP was restored."
        elif k in ("Down", "Up"):                            # the game's list wraps
            n = sum(1 for mv in self.party[self.pcur]["moves"] if mv)
            self.pp_cursor = (self.pp_cursor + (1 if k == "Down" else -1)) % n

    def on_evo(self, k):
        if self.btext and self.btext != self.cfg.get("stale_btext"):
            # the scene's move-learn texts go to the battle buffer; gStringVar4 keeps the congratulations text
            low, answer = self.btext.lower(), self.cfg.get("answer")     # answer: the learn question is learn_move's
            if k == "A" and "delete a move" in low:
                if not answer:
                    self.bad.append("A on the learn question")  # YES (cursor starts on YES): the forget screen
                    return
                self.screen, self.fcur = "forget", 0
            elif k == "B" and "delete a move" in low and answer:
                self.btext = "Stop learning Ember?"
            elif k == "A" and "stop learning" in low:
                self.btext = "M0 did not learn Ember."
            elif k == "A" and "poof" in low:
                self.btext = "M0 forgot a move."
            elif k == "A" and "forgot" in low:
                self.btext = "And... M0 learned Ember!"
            elif k == "A" and ("learned" in self.btext or "did not learn" in low):
                if self.cfg.get("evo_learned"):
                    self.party[self.pcur]["moves"][1] = 52
                self.screen, self.msg = "puse", ""
            elif k == "A":
                self.btext = {"M0 is trying to learn Ember.": "But, M0 can't learn more than four moves."}.get(
                    self.btext, "Delete a move to make room for Ember?")
            else:
                self.bad.append(f"{k} in the evolution scene")
            return
        if k == "A" and "evolved into" in self.msg:
            self.party[self.pcur]["species"] = self.evo_species
            if self.cfg.get("evo_learn"):                   # four moves known and the evolution learns one
                self.use_up()
                self.btext = "M0 is trying to learn Ember."
                return
            if self.cfg.get("evo_learned"):                 # a free move slot: "X learned Y!" in the battle buffer
                self.use_up()
                self.btext = "M0 learned Ember!"
                return
            self.use_up()
            self.screen, self.msg = "puse", ""
        elif k == "B" and "is evolving" in self.msg and self.stoppable:   # a stone's scene ignores B
            self.msg = "Huh? M0\nstopped evolving!"            # the page waits for a key
            self.cancelled = True
        elif k == "A" and "stopped evolving" in self.msg:
            self.screen, self.msg = "puse", ""

    def on_forget(self, k):                                  # the forget-move screen: 4 moves + the new one
        if self.fq and k == "A" and self.fcur < 4:           # the party menu's: back to it with the result pages
            self.fslot = self.fcur
            self.screen, self.msg, self.fq = "puse", "1, 2, and... ... ... Poof!", "texts"
        elif k in ("Down", "Up"):
            self.fcur = max(0, min(4, self.fcur + (1 if k == "Down" else -1)))
        elif k == "A" and self.fcur < 4:
            self.party[self.pcur]["moves"][self.fcur] = 52
            self.screen, self.btext = "evo", "1, 2, and... ... ... Poof!"
        else:
            self.bad.append(f"forget {k}")


def state(g):
    mons = [NS(personality=m["p"], held_item=m["held"], nickname=f"M{i}", species=m["species"], level=m["level"],
               hp=m["hp"], max_hp=m["mx"], status=m["status"], moves=list(m["moves"]), pp=list(m["pp"]), is_egg=False,
               pp_bonuses=list(m.get("ups", [0] * 4)))
            for i, m in enumerate(g.party)]
    return GameState(frame=0, mode="overworld" if g.screen == "over" else "unknown", map_group=0, map_num=0,
                     x=0, y=0, party=mons)


def make_exec(g):
    prof = make_profile()
    prof.symbols["gBagPosition.cursor"] = sym(BAGPOS + 10, 2)
    prof.layouts["Bag"]["pockets"]["TM/HM"] = {"index": 1, "offset": 0, "slots": 4}
    prof.symbols.update({"gDisplayedStringBattle": sym(BTEXT, 0x100), "gBattlerControllerFuncs": sym(BCTRL, 16),
                         "gActionSelectionCursor": sym(BACT, 1), "gMoveSelectionCursor": sym(BMOV, 1),
                         "gPlayerParty": sym(PARTY, 600), "gBattleMons": sym(BMONS, 384), "gMoveForgetCursor": sym(FORGET, 1)})
    prof.layouts.update({"BattlePokemon": dict(fb.LAY), "BattlePokemon.stride": fb.STRIDE})
    prof.mode_signatures["move_forget"] = CB_FORGET
    prof.battle_signatures["yes_no"] = fb.YESNO
    tables = fb.FakeTables()
    tables.move_names = {33: "Tackle", 45: "Growl", 10: "Scratch", 22: "Vine Whip", 52: "Ember"}
    actor = BattleActor(g, prof, tables, reader=lambda c, p: state(g))
    ex = Executor(g, prof, make_rom(), reader=lambda c, p: state(g), battle=actor)
    ex._items_cache = ITEMS
    ex._read_bag = lambda: {"Items": [{"id": i, "name": ITEMS[i]["name"], "qty": 1} for i in g.bag.get(0, [])],
                            "Poké Balls": [], "TM/HM": [{"id": i, "name": ITEMS[i]["name"], "qty": 1} for i in g.bag.get(1, [])]}
    return ex


def keys(g, screen):
    return [k for k, s in g.log if s == screen]


def test_potion_on_slot_heals_and_ends_in_overworld():
    g = UseGame()
    r = make_exec(g).use_item("Potion", 1)
    assert r["status"] == "done" and r["reason"] == "used" and g.party[0]["hp"] == 20
    assert r["item_event"]["type"] == "item_used" and r["item_event"]["effect"]["hp"] == [10, 20]
    assert r["qty"] == {"before": 1, "after": 0} and g.screen == "over" and g.bad == []
    assert keys(g, "ctx").count("A") == 1 and keys(g, "puse").count("A") == 1       # USE once, one party slot once


@pytest.mark.parametrize("slot", [None, 1])
def test_an_item_with_no_party_target_needs_no_slot_and_reports_the_bag_change(monkeypatch, slot):
    monkeypatch.setitem(ITEMS, 880, {"id": 880, "name": "Gift Box", "pocket": "Items", "field_use": 4, "field_use_func": "0x1"})
    for i in (900, 901):                                    # the game's shared "can't use that here" function
        monkeypatch.setitem(ITEMS, i, {"id": i, "name": f"Fossil {i}", "pocket": "Items", "field_use": 4, "field_use_func": "0x2"})
    g = UseGame(bag={0: [28, 880, 900]})
    g.use_up = lambda: g.bag[0].append(102)                 # USE keeps the box and gives a candy
    ex = make_exec(g)
    r = ex.use_item("Gift Box", slot)
    assert (r["status"], r["reason"]) == ("done", "used") and g.screen == "over" and not g.bad, r
    assert r["bag_changes"] == {"Rare Candy": {"before": 0, "after": 1}} == r["item_event"]["bag_changes"]
    assert "used the repel" in r["hint"] and "puse" not in {s for _, s in g.log}
    g.use_up = lambda: None                                 # nothing in the bag moves: never claimed as used
    r = ex.use_item("Gift Box", slot)
    assert r["reason"] == "used_unverified" and r["bag_changes"] == {} and "item_event" not in r
    n = len(g.log)
    assert ex.use_item("Fossil 900", slot)["reason"] == "not_usable" and len(g.log) == n


def _own_function(monkeypatch, **kw):
    monkeypatch.setitem(ITEMS, 880, {"id": 880, "name": "Honey", "pocket": "Items", "field_use_func": "0x1", **kw})
    for i in (900, 901):
        monkeypatch.setitem(ITEMS, i, {"id": i, "name": f"Fossil {i}", "pocket": "Items", "field_use": 4, "field_use_func": "0x2"})
    g = UseGame(bag={0: [28, 880]})
    return g, make_exec(g)


@pytest.mark.parametrize("use,func,reason", [(1, "0x1", "needs_slot"), (5, "0x1", "needs_slot"), (1, "0x2", "not_usable"),
                                             (4, None, "not_usable"), (None, "0x1", "not_usable")])
def test_an_item_that_needs_a_slot_or_has_no_use_presses_nothing(monkeypatch, use, func, reason):
    g, ex = _own_function(monkeypatch, field_use=use, field_use_func=func)
    r = ex.use_item("Honey")
    assert (r["status"], r["reason"]) == ("failed", reason) and g.log == []


def test_an_unknown_field_type_is_used_without_a_target_and_not_claimed(monkeypatch):
    g, ex = _own_function(monkeypatch, field_use=9)
    r = ex.use_item("Honey")
    assert (r["status"], r["reason"], r["bag_changes"]) == ("done", "used_unverified", {}) and "item_event" not in r
    assert keys(g, "puse") == ["B"] and g.screen == "over" and not g.bad      # a party screen it opens is only closed


def test_an_item_that_starts_a_battle_is_interrupted_with_the_item_logged_and_no_b(monkeypatch):
    g, ex = _own_function(monkeypatch, field_use=2)
    on_ctx, read = g.on_ctx, ex._state

    def use(k):
        if k != "A":
            return on_ctx(k)
        g.use_up()
        g.screen, g.msg = "evo", "RED used the Honey."            # a callback the menus do not know: the battle's

    def state():
        s = read()
        s.mode = "battle" if g.screen == "evo" else s.mode
        return s
    g.on_ctx, ex._state = use, state
    r = ex.use_item("Honey")
    assert (r["status"], r["reason"], r["state_summary"]["mode"]) == ("interrupted", "battle", "battle")
    assert r["item_event"]["bag_changes"] == {"Honey": {"before": 1, "after": 0}} and keys(g, "evo") == []


@pytest.mark.parametrize("rom,no,yes", [
    ("pokemon-hns-79ee6df0", ("Radio", "Squirtbottle", "Vs. Seeker", "Helix Fossil", "Nugget", "Persim Berry", "Strange Ball"),
     ("Town Map", "Coin Case", "Honey", "Escape Rope", "Lure", "Potion", "Poké Flute", "Rarecandy Box", "Exp. Share")),
    ("seaglass-3.0-b9f4d332", ("Vs. Seeker", "Nugget", "Great Ball"), ("Honey", "Escape Rope", "Lure", "Coin Case", "Potion")),
    ("emerald-us-f3ae0881", ("DEVON SCOPE", "NUGGET", "ULTRA BALL", "RED FLUTE"),
     ("ESCAPE ROPE", "COIN CASE", "POTION", "BLACK FLUTE", "ITEMFINDER"))])
def test_the_games_cannot_use_function_is_told_apart_in_each_roms_item_table(rom, no, yes):
    from pipeline import paths
    from pipeline.nuzlocke.lookups import Extracted
    ex = make_exec(UseGame())
    ex._items_cache = Extracted(paths.rom_dir(rom) / "extracted").items
    got = {n: ex._cannot_use(ex._find_item(n)[0]) for n in no + yes}
    assert got == {**dict.fromkeys(no, True), **dict.fromkeys(yes, False)}


def test_a_rod_is_refused_before_any_press_and_points_to_fish(monkeypatch):
    monkeypatch.setitem(ITEMS, 262, {"id": 262, "name": "OLD ROD", "pocket": "Items", "field_use": 2, "field_use_func": "0x3"})
    g = UseGame(bag={0: [262]})
    r = make_exec(g).use_item("Old Rod")
    assert (r["status"], r["reason"]) == ("failed", "use_fish") and "fish" in r["hint"] and not g.log


def test_status_cure_antidote():
    g = UseGame(bag={0: [43]})
    g.party[1]["status"] = 8
    r = make_exec(g).use_item("Antidote", 2)
    assert r["status"] == "done" and g.party[1]["status"] == 0 and g.bad == []


def test_no_effect_is_reported_and_nothing_used_up():
    g = UseGame()
    g.party[0]["hp"] = 20
    g.on_puse_orig = g.on_puse
    g.on_puse = lambda k: (setattr(g, "msg", "It won't have any effect.") if k == "A" else g.on_puse_orig(k))
    r = make_exec(g).use_item("Potion", 1)
    assert r["status"] == "failed" and r["reason"] == "no_effect" and "effect" in r["hint"] and g.screen == "over"
    assert g.bag[0] == [28]


def test_game_refusal_printed_straight_from_rom_is_the_hint():
    # party_menu.c: gText_WontHaveEffect ("...{PAUSE_UNTIL_PRESS}") goes straight to the text printer (never gStringVar4,
    # which keeps "Use on which Pokémon?"); a key dismisses it and the party prompt returns (live, a capped Rare Candy)
    printers, refusal = EW + 0x3E000, 0x3800
    g = UseGame(bag={0: [102]})
    g.party[0]["level"] = 15
    ex = make_exec(g)
    ex.profile.symbols["gTextPrinters"] = sym(printers, 32 * 0x24)
    rom = bytearray(ex.rom.bytes_at(ROM_BASE, len(ex.rom)))
    rom[refusal - 1] = 0xFF
    raw = encode_text("It won't have any effect.")
    rom[refusal:refusal + len(raw)] = raw + b"\xff"
    ex.rom = RomImage.from_bytes(bytes(rom))
    orig = g.on_puse

    def on_puse(k):
        if getattr(g, "refusing", False):                    # the paused refusal page eats one key
            g.refusing = False
            return
        if k == "A":
            g.refusing = True
            struct.pack_into("<I", g.ew, printers - EW, ROM_BASE + refusal + 5)   # the printer mid-string
            return
        orig(k)
    g.on_puse = on_puse
    r = ex.use_item("Rare Candy", 1, allow_over_cap=True)
    assert r["status"] == "failed" and r["reason"] == "no_effect", r
    assert "it won't have any effect." in r["hint"] and "not used up" in r["hint"], r["hint"]
    assert "allow_over_cap" in r["hint"] and "game" in r["hint"] and g.screen == "over" and g.bag[0] == [102]


def test_padded_item_name_is_unknown_and_nothing_is_used():
    """A5: the rules engine matches item names exactly (lowercased), so "Rare Candy " slipped past the level cap and
    " Revive" past banned_items while the executor stripped and used them. The executor now fails closed too."""
    for name, bag in (("Rare Candy ", {0: [102]}), (" Revive", {0: [33]}), ("Rare  Candy", {0: [102]})):
        g = UseGame(bag=bag)
        ex = make_exec(g)
        for r in (ex.use_item(name, 1), ex.give_item(1, name)):
            assert r["status"] == "failed" and r["reason"] == "unknown_item", (name, r)
        assert g.log == [] and g.bag == bag


def test_dead_target_refused_before_any_press():
    g = UseGame(bag={0: [33]})
    g.party[0]["hp"] = 0
    r = make_exec(g).use_item("Revive", 1)
    assert r["reason"] == "dead" and g.log == []


def test_tm_teach_event_and_learn_prompt_handover():
    g = UseGame(bag={0: [], 1: [289]})
    r = make_exec(g).use_item("TM01", 1)
    assert r["status"] == "done" and any(e["type"] == "tm_taught" and e["move"] == 7 for e in r["new_events"])
    g2 = UseGame(bag={0: [102]})
    g2.learn = True
    n = len(g2.log)
    r2 = make_exec(g2).use_item("Rare Candy", 1)
    assert r2["status"] == "interrupted" and r2["reason"] == "learn_move" and "delete a move" in r2["prompt"]["text"].lower()
    assert [k for k, s in g2.log[n:]][-1] == "A" and g2.screen == "puse"      # nothing pressed after the prompt appeared


def test_tm_on_four_moves_hands_over_on_page_one(monkeypatch):
    import pipeline.battle.preview as pv
    g = UseGame(bag={0: [], 1: [289]})
    g.learn = True
    ex = make_exec(g)
    ex.battle.tables.move_names[46] = "Roar"
    seen = []
    monkeypatch.setattr(pv, "move_learn_packet", lambda mon, mid, t: seen.append((mon.moves, mid)) or {"options": [
        {"option": "skip"}]})
    r = ex.use_item("TM01", 1)
    assert r["status"] == "interrupted" and r["reason"] == "learn_move"
    assert "should a move be deleted" in r["prompt"]["text"] and g.screen == "puse" and g.log[-1][0] == "A"
    # the battle prompt's packet (task 30 fault 9): the new move and the current ones, to choose what to forget
    assert r["packet"] == {"options": [{"option": "skip"}]} and r["move"] == "Roar" and seen[0][1] == 46, r


def test_a_candys_learn_packet_reads_the_pokemon_after_its_level_up(monkeypatch):
    import pipeline.battle.preview as pv
    g = UseGame(bag={0: [102]})
    g.learn, was, seen = True, g.party[0]["level"], []
    ex = make_exec(g)
    ex.battle.tables.move_names[52] = "Ember"
    monkeypatch.setattr(pv, "move_learn_packet", lambda mon, mid, t: seen.append((mon.level, mid)) or {"options": []})
    r = ex.use_item("Rare Candy", 1)
    assert r["reason"] == "learn_move" and seen == [(was + 1, 52)], (r, seen)


def ctx_game(pocket, cur=0):
    """The bag with ``pocket``'s item menu open (item 28 stands in for the item; its list is the pocket's)."""
    g = UseGame()
    g.ctx_pocket = lambda: pocket
    g.screen, g.item, g.cur = "ctx", 28, cur
    g.sync()
    return g, make_exec(g).menus


def test_tm_menu_with_a_blank_cell_is_read_from_its_rom_list_and_use_chosen():
    """item 110: the TM/HM menu is a const ROM list {USE, GIVE, DUMMY, CANCEL} (the bag's buffer stays zero), and the
    DUMMY entry has no function: it was no candidate at all ("0 candidate action lists for 4 entries")."""
    g, d = ctx_game("TM/HM")
    assert d.context_entries() == ["USE", "GIVE", "", "CANCEL"]
    assert d.ctx_select("USE", "t") == 0 and g.log == []
    g.on_ctx("A")
    assert g.screen == "puse" and g.bad == []


def test_each_pocket_menu_is_read_and_every_entry_reached_through_the_grid_never_the_blank():
    want = {"Items": ["USE", "GIVE", "TOSS", "CANCEL"], "Key Items": ["USE", "REGISTER", "", "CANCEL"],
            "TM/HM": ["USE", "GIVE", "", "CANCEL"], "Poké Balls": ["GIVE", "", "TOSS", "CANCEL"],
            "Berries": ["CHECK TAG", "", "USE", "GIVE", "TOSS", "CANCEL"]}
    for pocket, texts in want.items():
        for target in [t for t in texts if t]:
            g, d = ctx_game(pocket)
            assert d.context_entries() == texts, pocket
            i = d.ctx_select(target, "t")
            assert texts[i] == target and g.cur == i and g.bad == [], (pocket, target)
            assert all(k in ("Up", "Down", "Left", "Right") for k, _ in g.log)
    g, d = ctx_game("TM/HM")
    d.ctx_select("CANCEL", "t")
    assert [k for k, _ in g.log] == ["Right", "Down"]            # USE -> GIVE -> CANCEL: Down from USE is the blank
    g, d = ctx_game("Items")
    try:
        d.ctx_select("", "t")
        raise AssertionError("a blank cell was selectable")
    except tm.MenuError as e:
        assert e.reason == "entry_not_found" and g.log == []


def test_an_item_menu_of_unknown_shape_is_menu_desync_with_the_facts():
    g, d = ctx_game("Items")
    g.ctx_ids = [0, 3, 4, 1]                                     # CANCEL not last: no item_menu.c list looks so
    g.sync()
    try:
        d.context_entries()
        raise AssertionError("an unknown list was read")
    except tm.MenuError as e:
        assert e.reason == "menu_desync" and "0 candidate action lists for 4 entries" in e.hint
        assert "sMenu" in e.hint and e.facts["screen"] == "field_bag" and e.facts["candidates"] == []
    assert g.log == []


def test_tm_that_cannot_be_learned_is_failed_with_the_games_text():
    g = UseGame(bag={0: [], 1: [289]})
    orig = g.on_puse

    def on_puse(k):
        if k == "A" and g.pcur != 7:
            g.msg = "M0 and Fire Punch are not compatible. Fire Punch can't be learned."
            return
        orig(k)
    g.on_puse = on_puse
    r = make_exec(g).use_item("TM01", 1)
    assert (r["status"], r["reason"]) == ("failed", "cannot_learn") and "not compatible" in r["hint"]
    assert g.party[0]["moves"] == [33, 0, 0, 0] and g.bag[1] == [289] and g.bad == []


def test_tm_row_is_read_after_the_bag_sorts_the_pocket():
    g = UseGame(bag={0: [], 1: [298, 293]})                 # RAM order [TM10, TM05]; the bag opens sorted [TM05, TM10]
    r = make_exec(g).use_item("TM05", 1)
    assert r["status"] == "done" and g.party[0]["moves"][1] == 5 and g.bag[1] == [298] and g.bad == []


def test_tm_question_naming_another_move_is_refused_without_yes():
    taps = []
    d = NS(screen=lambda: "bag", message=lambda: "teach hidden power to a pokémon?", yes_no=lambda: True,
           sel_cursor=lambda: 0, tap=lambda k, n: taps.append(k), c=NS(advance=lambda n: 0))
    ex = make_exec(UseGame())
    try:
        ex._tm_prompts(d, ITEMS[293])
        raise AssertionError("no refusal")
    except tm.MenuError as e:
        assert e.reason == "menu_desync"
    assert taps == ["B"]
    taps.clear()
    d.message = lambda: "teach roar to a pokémon?"
    d.screen = iter(["bag", "party_menu"]).__next__
    ex._tm_prompts(d, ITEMS[293])
    assert taps == ["A"]


def test_evolution_is_advanced_and_logged_never_cancelled():
    g = UseGame(bag={0: [211]})
    r = make_exec(g).use_item("Fire Stone", 1)
    assert r["status"] == "done" and g.party[0]["species"] == 256 and not getattr(g, "cancelled", False)
    assert any(e["type"] == "evolution" and e["from"] == "Sp255" and e["to"] == "Sp256" and e["to_species"] == 256 for e in r["new_events"])
    assert keys(g, "evo") == ["A"]                                  # A only at the result text
    # a stone's scene cannot be stopped (pokemon.c passes canStopEvo FALSE): B does nothing, the evolution is reported
    g2 = UseGame(bag={0: [211]})
    r2 = make_exec(g2).use_item("Fire Stone", 1, allow_evolution=False)
    assert r2["status"] == "done" and g2.party[0]["species"] == 256 and not getattr(g2, "cancelled", False)
    assert any(e["type"] == "evolution" and e["to_species"] == 256 for e in r2["new_events"])
    assert any("could not be stopped" in n for n in r2["notes"]) and not any("cancelled" in n for n in r2["notes"])
    assert set(keys(g2, "evo")) == {"B", "A"} and keys(g2, "evo")[-1] == "A" and g2.bad == []


def test_rare_candy_evolution_stopped_presses_the_stopped_page_and_logs_the_level():
    # a Rare Candy's scene can be stopped: B, then "Huh? X stopped evolving!" waits for A (evolution_scene.c CANCEL_MSG)
    g = UseGame(bag={0: [102]})
    g.cfg["candy_evolves"] = True
    r = make_exec(g).use_item("Rare Candy", 1, allow_evolution=False)
    assert r["status"] == "done" and r["reason"] == "used" and g.cancelled and g.party[0]["species"] == 255
    assert r["item_event"]["type"] == "item_used" and any(e["type"] == "level_up" for e in r["new_events"])
    assert not any(e["type"] == "evolution" for e in r["new_events"])
    assert r["notes"] == ["evolution cancelled (allow_evolution=False)"]
    assert keys(g, "evo")[-1] == "A" and keys(g, "evo").count("A") == 1 and g.screen == "over" and g.bad == []


def evo_learn_game(monkeypatch=None, seen=None):
    g = UseGame(bag={0: [211]})
    g.party[0].update(moves=[33, 45, 10, 22], pp=[5, 5, 5, 5])
    g.cfg.update(evo_learn=True, answer=True)
    if monkeypatch is not None:
        monkeypatch.setattr(actor_mod, "move_learn_packet",
                            lambda mon, mid, tb, rules=None, **kw: seen.append((mon.personality, mid)) or {"packet": "L"})
    return g


def _mcp(monkeypatch, g, ex):
    from pipeline import mcp_server
    monkeypatch.setattr(mcp_server, "_ctx", {"client": g, "profile": ex.profile, "executor": ex})
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: state(g))
    return mcp_server


def test_evolution_that_learns_a_move_with_four_known_hands_over_without_pressing_the_question(monkeypatch):
    # field evolution: "Congratulations! ... evolved into" stays in gStringVar4 while the learn texts go to the battle
    # buffer; a stale A there answers YES to "Delete a move...?" and forgets a move nobody chose. The battle actor
    # adopts the scene: A on its two learn pages, none on the question, which comes back with the packet
    seen = []
    g = evo_learn_game(monkeypatch, seen)
    ex = make_exec(g)
    r = ex.use_item("Fire Stone", 1)
    assert g.bad == [] and g.party[0]["moves"] == [33, 45, 10, 22] and g.screen == "evo"
    assert keys(g, "evo") == ["A", "A", "A"]                        # congratulations, trying to learn, can't learn more
    assert r["status"] == "interrupted" and r["reason"] == "evolution_learn_move", r
    assert "delete a move" in r["prompt"]["text"].lower() and "learn_move" in r["hint"] and "ask_user" not in r["hint"]
    assert r["packet"] == {"packet": "L"} and r["move"] == "Ember" and seen == [(0x1000, 52)]
    assert any(e["type"] == "evolution" and e["to_species"] == 256 for e in r["new_events"])
    assert ex._battle._evo["field"] and ex._battle._evo["personality"] == 0x1000


def test_learn_move_answers_a_field_evolution_scene_and_closes_the_menus(monkeypatch):
    g = evo_learn_game(monkeypatch, [])
    ex = make_exec(g)
    ex._battle._evo = {"cb2": CB_EVO, "nick": "M1", "personality": 0x1001, "decision": "allow"}   # stale: a battle's
    assert ex.use_item("Fire Stone", 1)["reason"] == "evolution_learn_move"
    r = _mcp(monkeypatch, g, ex).learn_move(3, "Ember over Vine Whip")
    assert r["status"] == "done" and r["reason"] == "replaced", r
    assert g.party[0]["moves"] == [33, 45, 10, 52] and g.party[1]["moves"] == [33, 0, 0, 0]
    assert g.screen == "over" and g.bad == [] and ex._battle._evo is None
    assert not any(e["type"] == "battle_end" for e in r["new_events"])
    ml = [e for e in r["new_events"] if e["type"] == "move_learned"]
    assert [(e["mon"], e["forgot"], e["learned"]) for e in ml] == [("M0", "Vine Whip", "Ember")], r


def test_learn_move_none_in_a_field_evolution_scene_keeps_the_moves(monkeypatch):
    g = evo_learn_game(monkeypatch, [])
    ex = make_exec(g)
    ex.use_item("Fire Stone", 1)
    r = _mcp(monkeypatch, g, ex).learn_move(None, "keep")
    assert r["status"] == "done" and r["reason"] == "skipped", r
    assert g.party[0]["moves"] == [33, 45, 10, 22] and g.screen == "over" and g.bad == []
    assert [e["type"] for e in r["new_events"]] == ["move_skipped"]


def test_field_evolution_without_a_packet_falls_back_to_ask_user(monkeypatch):
    # the actor cannot build the packet: the adoption is dropped and learn_move does not answer inside the scene
    g = evo_learn_game()
    ex = make_exec(g)
    monkeypatch.setattr(actor_mod, "move_learn_packet", lambda *a, **k: 1 / 0)
    r = ex.use_item("Fire Stone", 1)
    assert r["reason"] == "evolution_learn_refused" and "ask_user" in r["hint"] and ex._battle._evo is None, r
    assert g.bad == [] and g.party[0]["moves"] == [33, 45, 10, 22]
    n = len(g.log)
    assert _mcp(monkeypatch, g, ex).learn_move(0, "x")["status"] == "failed" and len(g.log) == n


def test_stale_battle_evolution_does_not_capture_a_later_field_tm_question(monkeypatch):
    g = UseGame(bag={0: [], 1: [289]})
    g.learn = True
    ex = make_exec(g)
    ex._battle._evo = {"cb2": CB_PARTY, "nick": "M1", "personality": 0x1001, "decision": "allow"}   # stale
    r = ex.use_item("TM01", 1)
    assert r["reason"] == "learn_move" and "item_event" not in r          # the learn writes the TM's one item_used
    assert ex._tm_pending["item"] == "TM01"
    calls = []
    monkeypatch.setattr(ex, "field_learn_move", lambda forget: calls.append(forget) or {"reason": "field"})
    assert _mcp(monkeypatch, g, ex).learn_move(2, "x")["reason"] == "field" and calls == [2]


def test_evolution_with_a_stale_battle_question_still_completes():
    g = UseGame(bag={0: [211]})
    g.btext = g.cfg["stale_btext"] = "Delete a move to make room for Tackle?"   # the last battle's question
    r = make_exec(g).use_item("Fire Stone", 1)
    assert r["status"] == "done" and g.party[0]["species"] == 256 and g.bad == [] and keys(g, "evo") == ["A"]


def test_evolution_that_learns_into_a_free_slot_passes_the_learned_page():
    g = UseGame(bag={0: [211]})
    g.cfg["evo_learned"] = True
    r = make_exec(g).use_item("Fire Stone", 1)
    assert r["status"] == "done" and g.party[0]["moves"][1] == 52 and keys(g, "evo") == ["A", "A"] and g.bad == []


def candy_evo_game(evo_learn=False):
    # a Rare Candy on a Pokémon that knows four moves: the level-up move asks the party menu's question, and the same
    # level evolves it once the learn is over (party_menu.c Task_TryLearningNextMove -> PartyMenuTryEvolution)
    g = UseGame(bag={0: [102]})
    g.party[0].update(moves=[33, 45, 10, 22], pp=[5, 5, 5, 5])
    g.learn = True
    g.cfg.update(field_q=True, candy_evo=True, evo_learn=evo_learn, answer=evo_learn)
    return g


def test_rare_candy_learn_then_evolution_is_played_and_logged(monkeypatch):
    for forget, reason in ((0, "replaced"), (None, "skipped")):
        g = candy_evo_game()
        ex = make_exec(g)
        assert ex.use_item("Rare Candy", 1)["reason"] == "learn_move"
        r = _mcp(monkeypatch, g, ex).learn_move(forget, "x")
        assert r["status"] == "done" and r["reason"] == reason, r
        assert g.party[0]["species"] == 256 and g.screen == "over" and g.bad == [] and keys(g, "evo") == ["A"]
        assert [e for e in r["new_events"] if e["type"] == "evolution"] == [
            {"type": "evolution", "from": "Sp255", "to": "Sp256", "to_species": 256, "slot": 0,
             "personality": 0x1000}], r
        assert g.party[0]["moves"] == ([7, 45, 10, 22] if forget == 0 else [33, 45, 10, 22])
        assert r["learned"] is (forget == 0)
        assert [e for e in r["new_events"] if e["type"] == "move_learned"] == ([
            {"type": "move_learned", "move": 7, "slot": 0, "personality": 0x1000, "move_slot": 0,
             "forgot": 33}] if forget == 0 else [])


def test_rare_candy_learn_follows_use_items_allow_evolution(monkeypatch):
    # learn_move answers the question use_item(allow_evolution=False) raised: the evolution after it is stopped too
    for allow in (False, True):
        g = candy_evo_game()
        g.stoppable = True                                  # a Rare Candy's scene can be stopped
        ex = make_exec(g)
        assert ex.use_item("Rare Candy", 1, allow_evolution=allow)["reason"] == "learn_move"
        r = _mcp(monkeypatch, g, ex).learn_move(0, "x")
        assert r["status"] == "done" and r["reason"] == "replaced" and g.screen == "over" and g.bad == [], r
        assert [e["type"] for e in r["new_events"]] == (["move_learned"] if not allow else ["move_learned", "evolution"]), r
        assert g.party[0]["species"] == (255 if not allow else 256)
        assert r["notes"] == (["evolution cancelled (allow_evolution=False)"] if not allow else [])
        assert ex._learn_allow_evo is True                  # consumed by the learn it was for
    # a stale False (its question was left some other way) does not rule a later TM's learn
    g = UseGame(bag={0: [], 1: [289]})
    g.learn = True
    ex = make_exec(g)
    ex._learn_allow_evo = False
    assert ex.use_item("TM01", 1)["reason"] == "learn_move" and ex._learn_allow_evo is True


def test_rare_candy_learn_then_evolution_that_learns_hands_its_question_to_learn_move(monkeypatch):
    seen = []
    g = candy_evo_game(evo_learn=True)
    monkeypatch.setattr(actor_mod, "move_learn_packet",
                        lambda mon, mid, tb, rules=None, **kw: seen.append((mon.personality, mid)) or {"packet": "L"})
    ex = make_exec(g)
    ex.use_item("Rare Candy", 1)
    mcp = _mcp(monkeypatch, g, ex)
    r = mcp.learn_move(0, "Fire Punch over Tackle")
    assert r["status"] == "interrupted" and r["reason"] == "evolution_learn_move", r
    assert r["packet"] == {"packet": "L"} and r["move"] == "Ember" and seen == [(0x1000, 52)] and "learn_move" in r["hint"]
    assert any(e["type"] == "evolution" and e["to_species"] == 256 for e in r["new_events"]) and g.bad == []
    r2 = mcp.learn_move(3, "Ember over Vine Whip")
    assert r2["status"] == "done" and r2["reason"] == "replaced", r2
    assert g.party[0]["moves"] == [7, 45, 10, 52] and g.screen == "over" and g.bad == []


def test_rare_candy_used_then_menus_never_close_keeps_its_events():
    # the candy is used up and the level gained before the closing loop: its events survive the loop's MenuError
    g = UseGame(bag={0: [102]})
    g.on_puse = lambda k, on=g.on_puse: None if k == "B" else on(k)     # B never closes the party screen
    r = make_exec(g).use_item("Rare Candy", 1)
    assert r["status"] == "failed" and r["reason"] == "not_closed", r
    assert r["item_event"]["type"] == "item_used" and r["item_event"]["effect"]["level"] == [5, 6]
    assert [e["type"] for e in r["new_events"]] == ["level_up"] and r["qty"] == {"before": 1, "after": 0}
    assert "by hand" in r["hint"] and "team" in r["hint"]


def test_rare_candy_used_then_a_bridge_error_while_closing_keeps_its_events(monkeypatch):
    from pipeline.emu.client import BridgeTimeout
    g = UseGame(bag={0: [102]})
    ex = make_exec(g)

    def boom(*a, **k):
        raise BridgeTimeout("timed out")
    monkeypatch.setattr(ex, "_scenes", boom)
    n = len(g.log)
    r = ex.use_item("Rare Candy", 1)
    assert r["status"] == "failed" and r["reason"] == "bridge_error" and "BridgeTimeout" in r["hint"], r
    assert r["item_event"]["type"] == "item_used" and [e["type"] for e in r["new_events"]] == ["level_up"]
    assert keys(g, "puse")[-1] == "A" and len(g.log) > n                 # nothing pressed after the error
    # the state cannot be read either: the bridge error is handled as before, with no invented events
    g2 = UseGame(bag={0: [102]})
    g2.ping = lambda: None
    ex2 = make_exec(g2)
    monkeypatch.setattr(ex2, "_scenes", boom)
    monkeypatch.setattr(ex2, "_bag_qty", lambda rec, q=iter([1, 1]): next(q, None) or boom())
    r2 = ex2.use_item("Rare Candy", 1)
    assert r2["reason"] == "bridge_error" and "new_events" not in r2 and "item_event" not in r2, r2


def test_field_learn_move_keeps_the_learned_move_when_closing_hits_a_bridge_error(monkeypatch):
    from pipeline.emu.client import BridgeTimeout
    g = candy_evo_game()
    g.cfg["candy_evo"] = False
    ex = make_exec(g)
    assert ex.use_item("Rare Candy", 1, allow_evolution=False)["reason"] == "learn_move"
    adv = g.advance

    def advance(n):
        if g.party[0]["moves"][0] == 7:                                 # the move is written: the bridge drops
            raise BridgeTimeout("timed out")
        return adv(n)
    g.advance = advance
    r = _mcp(monkeypatch, g, ex).learn_move(0, "x")
    assert r.get("status") == "failed" and r["reason"] == "bridge_error", r
    assert [e["type"] for e in r["new_events"]] == ["move_learned"] and r["notes"] == []
    assert ex._learn_allow_evo is True


def test_pp_item_needs_a_move_and_other_refusals():
    g = UseGame(bag={0: [49]})
    ex = make_exec(g)
    assert ex.use_item("Ether", 1)["reason"] == "needs_move"
    assert ex.use_item("Potion", None)["reason"] == "needs_slot"
    assert ex.use_item("Repel", 1)["reason"] == "use_repel"
    assert ex.use_item("Nope", 1)["reason"] == "unknown_item"
    assert ex.use_item("Antidote", 1)["reason"] == "not_in_bag"
    assert g.log == []


def ether_game(**kw):
    g = UseGame(bag={0: [49]}, **kw)
    g.party[0].update(moves=[33, 45, 0, 0], pp=[5, 5, 0, 0])
    return g


def test_pp_item_on_an_empty_move_slot_refused_before_any_press():
    g = ether_game()
    r = make_exec(g).use_item("Ether", 1, move=3)
    assert r["status"] == "failed" and r["reason"] == "no_such_move" and g.log == []


def test_pp_item_restores_the_chosen_move():
    g = ether_game()
    r = make_exec(g).use_item("Ether", 1, move=1)
    assert r["status"] == "done" and g.party[0]["pp"] == [5, 15, 0, 0] and g.bad == []


def test_pp_item_dropped_down_never_confirms_the_wrong_move():
    g = ether_game(drop=("Down",))                     # the first Down (on the move list) does not move the cursor
    r = make_exec(g).use_item("Ether", 1, move=1)
    assert g.party[0]["pp"][0] == 5                    # move 0 was never restored
    assert r["status"] == "done" and g.party[0]["pp"] == [5, 15, 0, 0]


@pytest.mark.parametrize("iid, typed, ups, after", [(71, "PP Up", 0, 1), (71, "pp up", 2, 3), (72, "PP Max", 0, 3), (72, "Pp Max", 2, 3)])
def test_a_pp_up_goes_on_the_chosen_move(iid, typed, ups, after):
    g = ether_game()
    g.bag, g.party[0]["ups"] = {0: [iid]}, [3, ups, 0, 0]          # the other move's limit does not matter
    ex = make_exec(g)
    r = ex.use_item(typed, 1)
    assert r["reason"] == "needs_move" and "raises" in r["hint"] and g.log == []
    assert ex.use_item(typed, 1, move=2)["reason"] == "no_such_move" and g.log == []
    r = ex.use_item(typed, 1, move=1)
    assert (r["status"], r["reason"], r["qty"]) == ("done", "used", {"before": 1, "after": 0}), r
    assert g.party[0]["ups"] == [3, after, 0, 0] and g.party[0]["pp"] == [5, 15, 0, 0] and g.bad == [] and g.screen == "over"


@pytest.mark.parametrize("iid, typed", [(71, "PP Up"), (72, "PP Max")])
def test_a_move_with_three_pp_ups_takes_no_more_and_nothing_is_pressed(iid, typed):
    g = ether_game()
    g.bag, g.party[0]["ups"] = {0: [iid]}, [0, 3, 0, 0]
    r = make_exec(g).use_item(typed, 1, move=1)
    assert (r["status"], r["reason"]) == ("failed", "pp_up_limit") and g.log == [] and g.bag == {0: [iid]}
    g.bag = {0: [49]}
    assert make_exec(g).use_item("Ether", 1, move=1)["status"] == "done"       # the limit is the PP Ups' only


BERRIES = 4        # the pocket's index


class AskGame(UseGame):
    """A script's berry question: its bag is locked to the Berries pocket and A picks at once; B gives no item."""

    def __init__(self, berries=(519, 520), **kw):
        super().__init__(bag={0: [28, 102, 114], BERRIES: list(berries)}, **kw)
        self.screen, self.pocket, self.picked = "bag", BERRIES, None
        self.sync()

    def on_bag(self, k):
        if k in ("Down", "Up"):
            self.bcur = max(0, min(len(self.bag[BERRIES]), self.bcur + (1 if k == "Down" else -1)))
        elif k in ("A", "B"):
            if k == "A" and self.bcur < len(self.bag[BERRIES]):
                self.picked = self.bag[BERRIES].pop(self.bcur)
            self.screen = "over"


def ask(g, monkeypatch, screen="bag_choose"):
    for i, n in ((519, "Leppa Berry"), (520, "Aspear Berry")):
        monkeypatch.setitem(ITEMS, i, {"id": i, "name": n, "pocket": "Berries", "field_use": 1, "importance": 0})
    ex = make_exec(g)
    ex.profile.layouts["Bag"]["pockets"]["Berries"] = {"index": BERRIES, "offset": 0, "slots": 4}
    ex._read_bag = lambda: {p: [{"id": i, "name": ITEMS[i]["name"], "qty": 1} for i in g.bag.get(n, [])]
                            for p, n in (("Items", 0), ("Berries", BERRIES))}

    def read(c, p):
        st = state(g)
        if g.screen == "bag":
            st.screen = screen
        return st
    ex._read = read
    return ex


def test_the_item_a_script_asks_for_is_picked_in_its_bag(monkeypatch):
    g = AskGame()
    r = ask(g, monkeypatch).use_item("Aspear Berry")
    assert (r["status"], r["picked"], g.picked) == ("done", "Aspear Berry", 520), r
    assert r["bag_changes"] == {"Aspear Berry": {"before": 1, "after": 0}} and [k for k, _ in g.log] == ["Down", "A"]


@pytest.mark.parametrize("item, slot, berries, reason", [
    ("Potion", None, (519,), "wrong_pocket"), ("Rare Candy", None, (519,), "wrong_pocket"), ("Repel", None, (519,), "wrong_pocket"),
    ("Aspear Berry", None, (519,), "not_in_bag"), ("Aspear Berry", 1, (519, 520), "bad_slot"), ("Nope", None, (519,), "unknown_item")])
def test_a_wrong_pick_presses_nothing_and_leaves_the_scripts_bag_open(monkeypatch, item, slot, berries, reason):
    g = AskGame(berries)
    r = ask(g, monkeypatch).use_item(item, slot, allow_over_cap=True)
    assert (r["status"], r["reason"]) == ("failed", reason) and g.log == [] and g.screen == "bag"


def test_a_dropped_a_is_reported_and_a_cancelled_pick_is_over(monkeypatch):
    g = AskGame(drop=("A",))
    r = ask(g, monkeypatch).use_item("Leppa Berry")
    assert (r["status"], r["reason"]) == ("interrupted", "menu_desync") and g.picked is None and [k for k, _ in g.log] == ["A"]
    g = AskGame()
    ex = ask(g, monkeypatch)
    g.on_bag("B")
    assert ex.use_item("Leppa Berry")["reason"] == "needs_slot" and g.log == []       # the ordinary use again


def test_any_other_open_bag_picks_nothing(monkeypatch):
    g = AskGame()
    r = ask(g, monkeypatch, screen=None).use_item("Leppa Berry", 1)
    assert r["status"] != "done" and "picked" not in r and g.picked is None and not any(k == "A" for k, _ in g.log)


def test_use_repel_records_qty_and_refuses_without_one():
    g = UseGame(bag={0: [114]})
    r = make_exec(g).use_repel()
    assert r["status"] == "done" and r["item_event"] == {"type": "repel_used", "item": "Repel", "item_id": 114,
                                                          "qty_before": 1, "qty_after": 0}
    assert g.screen == "over" and g.bad == []
    g2 = UseGame(bag={0: [28]})
    assert make_exec(g2).use_repel()["reason"] == "not_in_bag" and g2.log == []


def test_take_item_from_mail_holder_refused():
    g = UseGame()
    g.party[0]["held"] = 9
    r = make_exec(g).take_item(1)
    assert r["reason"] == "mail_unsupported" and "5c-3b" in r["hint"] and g.log == []


def test_bag_scroll_offset_with_a_pocket_longer_than_the_visible_rows():
    ids = list(range(100, 112))
    g = Game(held=(0, 0), bag={0: ids})
    ex = tm.make_exec(g)
    ex._items_cache = {**tm.ITEMS, **{i: {"id": i, "name": f"It{i}", "pocket": "Items"} for i in ids}}
    ex._read_bag = lambda: {"Items": [{"id": i, "name": f"It{i}", "qty": 1} for i in ids], "Poké Balls": []}
    assert ex.give_item(1, "It109")["status"] == "done"             # index 9: scroll 5 + cursor 4
    assert g.party[0]["held"] == 109


def _with_shed_pair(g):
    # Ninjask and its Shedinja share one personality (CreateShedinja is a CopyMon, D-136)
    for sp in (291, 292):
        g.party.append(dict(p=0x2000, held=0, hp=10, mx=20, status=0, level=20, species=sp,
                            moves=[33, 0, 0, 0], pp=[10, 0, 0, 0]))
    g.sync()
    return g


def test_field_learn_move_with_a_ninjask_shedinja_pair_logs_no_evolution(monkeypatch):
    g = _with_shed_pair(candy_evo_game())
    g.cfg["candy_evo"] = False
    ex = make_exec(g)
    assert ex.use_item("Rare Candy", 1)["reason"] == "learn_move"
    r = _mcp(monkeypatch, g, ex).learn_move(0, "x")
    assert r["status"] == "done" and r["reason"] == "replaced", r
    assert not any(e["type"] == "evolution" for e in r["new_events"]), r["new_events"]


def test_use_item_on_the_second_of_a_same_personality_pair_reads_its_own_slot():
    g = _with_shed_pair(UseGame())
    r = make_exec(g).use_item("Potion", 4)                    # the Shedinja, after its Ninjask
    assert r["status"] == "done" and g.party[3]["hp"] == 20 and g.party[2]["hp"] == 10
    assert not any(e["type"] == "evolution" for e in r["new_events"]), r["new_events"]
    assert r["item_event"]["effect"]["hp"] == [10, 20]


def test_a_goal_refused_outside_the_overworld_keeps_the_open_learn_questions_allow_evolution(monkeypatch):
    # use_item(allow_evolution=False) leaves the learn question open; a field goal refused meanwhile (not_in_overworld,
    # nothing pressed) must not turn that False into True: learn_move still stops the evolution
    g = candy_evo_game()
    g.stoppable = True
    ex = make_exec(g)
    assert ex.use_item("Rare Candy", 1, allow_evolution=False)["reason"] == "learn_move"
    assert ex.party_order(1, 2)["reason"] == "not_in_overworld"
    r = _mcp(monkeypatch, g, ex).learn_move(0, "x")
    assert r["status"] == "done" and g.party[0]["species"] == 255, r


class RewordedEvoGame(UseGame):
    """The evolution scene's learn pages as Heart & Soul words them; `asks`: a No is asked to be confirmed."""
    WORDS = {"M0 is trying to learn Ember.": "M0 wants to learn the move Ember.",
             "But, M0 can't learn more than four moves.": "However, M0 already knows four moves.",
             "Delete a move to make room for Ember?": "Should another move be forgotten and replaced with Ember?",
             "Stop learning Ember?": "Do you want to give up on having M0 learn Ember?"}
    asks = True

    def sync(self):
        super().sync()
        if hasattr(self, "btext"):
            self.ew[BTEXT - EW:BTEXT - EW + 200] = encode_text(self.WORDS.get(self.btext, self.btext)).ljust(200, b"\xff")

    def on_evo(self, k):
        super().on_evo(k)
        if not self.asks and self.btext == "Stop learning Ember?":
            self.btext = "M0 did not learn Ember."


@pytest.mark.parametrize("asks", [True, False])
@pytest.mark.parametrize("forget", [3, None])
def test_an_evolutions_reworded_learn_question_is_handed_over_and_answered(monkeypatch, asks, forget):
    import pipeline.exec.items as items_mod
    from pipeline.battle.texts import load_texts
    for m in (actor_mod, items_mod):
        monkeypatch.setattr(m, "load_texts", lambda rom_id: load_texts("pokemon-hns-79ee6df0"))
    monkeypatch.setattr(actor_mod, "move_learn_packet", lambda *a, **k: {"packet": "L"})
    g = RewordedEvoGame(bag={0: [211]})
    g.asks = asks
    g.party[0].update(moves=[33, 45, 10, 22], pp=[5, 5, 5, 5])
    g.cfg.update(evo_learn=True, answer=True)
    ex = make_exec(g)
    r = ex.use_item("Fire Stone", 1)
    assert (r["reason"], r["move"]) == ("evolution_learn_move", "Ember") and keys(g, "evo") == ["A", "A", "A"], r
    r = _mcp(monkeypatch, g, ex).learn_move(forget, "x")
    assert (r["status"], r["reason"]) == ("done", "skipped" if forget is None else "replaced"), r
    assert g.party[0]["moves"] == [33, 45, 10, 22 if forget is None else 52] and g.screen == "over" and g.bad == []
    assert [e["type"] for e in r["new_events"]] == ["move_skipped" if forget is None else "move_learned"]


# -- count=: many uses in one call, through the MCP tool, the recorder and the rules ------------------------
class Mcp:
    """use_item as the player calls it (FastMCP's own argument checks included) on a game with a recorder and rules."""

    def __init__(self, g, path, monkeypatch):
        import pipeline.mcp_server as mcp
        from tests.test_rules_wiring import make
        path.mkdir()
        self.g, self.mcp, self.mode, self.mp = g, mcp, None, monkeypatch
        ex = make_exec(g)
        self.rec, self.dir, _ = make(path, [self.state()])
        self.rec._reader = lambda c, p: self.state()
        monkeypatch.setattr(ex, "_state", self.state)
        monkeypatch.setattr(mcp, "read_state", lambda c, p: self.state())
        monkeypatch.setattr(mcp, "_get_ctx", lambda: (g, ex.profile, ex))
        monkeypatch.setattr(mcp, "_recorder", lambda: self.rec)
        monkeypatch.setattr(mcp.control, "operation_lock", nullcontext)
        monkeypatch.setattr(mcp.control, "session_text", lambda: None)

    def state(self):
        s = state(self.g)
        s.badges, s.mode = [], self.mode or s.mode                   # no badge: the level cap is 15
        return s

    def __call__(self, item="Rare Candy", **kw):
        res = asyncio.run(self.mcp.mcp.call_tool("use_item", {"item": item, "slot": 0, **kw}))
        return json.loads(res.content[0].text)

    def events(self, *kinds):
        ev = [json.loads(x) for x in (self.dir / "events.jsonl").read_text().splitlines()]
        return [(e["id"], e["type"], e["data"]) for e in ev if not kinds or e["type"] in kinds]


@pytest.fixture
def mcp_on(tmp_path, monkeypatch):
    return lambda g, name="a": Mcp(g, tmp_path / name, monkeypatch)


def candies(n, level=5):
    g = UseGame(bag={0: [102] * n})
    g.party[0]["level"] = level
    g.sync()
    return g


def spent(g):
    return keys(g, "puse").count("A")


def after_use(g, n, act):
    """``act()`` as soon as the n-th item has been used up."""
    use_up, left = g.use_up, [n]

    def used():
        use_up()
        left[0] -= 1
        if left[0] == 0:
            act()
    g.use_up = used


def test_count_uses_exactly_that_many_and_logs_each_as_a_single_call_does(mcp_on):
    one, many = candies(5), candies(5)
    single = mcp_on(one, "single")
    for _ in range(3):
        assert single()["reason"] == "used"
    run = mcp_on(many, "many")
    r = run(count="3")                                               # a number sent as text counts as that number
    assert (r["status"], r["reason"], r["used"], r["count"], r["stopped"]) == ("done", "used", 3, 3, None), r
    assert r["qty"] == {"before": 5, "after": 2} and len(many.bag[0]) == 2 and many.party[0]["level"] == 8
    assert [e["type"] for e in r["new_events"]] == ["level_up"] * 3 and spent(many) == 3 and many.log == one.log
    assert run.events() == single.events() and r["event_ids"] == [i for i, *_ in run.events()]
    assert [d["effect"]["level"] for *_, d in run.events("item_used")] == [[5, 6], [6, 7], [7, 8]]
    assert many.screen == "over" and not many.bad and many.party[1]["level"] == 5


@pytest.mark.parametrize("count", [0, -1, "0", "three", 2.5])
def test_a_count_that_is_no_number_of_uses_presses_nothing(mcp_on, count):
    g = candies(3)
    run = mcp_on(g)
    try:
        r = run(count=count)
    except Exception as e:  # noqa: BLE001 - FastMCP refuses what is no whole number
        assert "count" in str(e) and isinstance(count, (str, float))
    else:
        assert (r["status"], r["reason"]) == ("failed", "bad_count"), r
    assert g.log == [] and len(g.bag[0]) == 3


def test_a_count_above_one_needs_a_slot(mcp_on):
    g = candies(3)
    assert mcp_on(g)(slot=None, count=2)["reason"] == "bad_count" and g.log == []


# what ends it: (item, bag, level, game set-up, uses it says, uses spent, status, stopped)
def _learns(g):
    """The second candy is spent and its level gained, then the game asks about a move (four known)."""
    def ask(k, on=g.on_puse):
        asks = g.learn
        on(k)
        if asks and k == "A":
            UseGame.use_up(g)
    g.party[0].update(moves=[33, 45, 10, 22], pp=[5, 5, 5, 5])
    g.cfg.update(field_q=True)
    g.on_puse = ask
    after_use(g, 1, lambda: setattr(g, "learn", True))


def _evolves(g):
    g.use_up = lambda on=g.use_up: None if g.screen == "evo" else on()     # the candy is spent before its scene, once
    after_use(g, 1, lambda: g.cfg.update(candy_evolves=True))


def _full_hp(g):
    after_use(g, 1, lambda: setattr(g, "on_puse", lambda k, on=g.on_puse: on(k) if k != "A" else setattr(
        g, "msg", "It won't have any effect.")))


def _dies(g):
    after_use(g, 1, lambda: g.party[0].update(hp=0))


def _never_closes(g):
    after_use(g, 1, lambda: setattr(g, "on_puse", lambda k: None))


STOPS = {
    "level cap": ("Rare Candy", [102] * 5, 13, None, 2, 2, "interrupted", "rule_blocked"),
    "bag runs out": ("Rare Candy", [102] * 2, 5, None, 2, 2, "done", "item_gone"),
    "evolution": ("Rare Candy", [102] * 5, 5, _evolves, 2, 2, "done", "evolution"),
    "learn question": ("Rare Candy", [102] * 5, 5, _learns, 2, 2, "interrupted", "learn_move"),
    "no effect": ("Potion", [28] * 5, 5, _full_hp, 1, 1, "interrupted", "no_effect"),
    "target dies": ("Potion", [28] * 5, 5, _dies, 1, 1, "interrupted", "rule_blocked"),
    "not done": ("Rare Candy", [102] * 5, 5, _never_closes, 1, 1, "failed", "not_closed"),
    "a stone": ("Fire Stone", [211] * 3, 5, None, 1, 1, "done", "evolution"),
}


@pytest.mark.parametrize("case", STOPS)
def test_count_stops_at_once_and_says_how_many_were_used(mcp_on, case):
    item, bag, level, setup, used, gone, status, stopped = STOPS[case]
    g = UseGame(bag={0: list(bag)})
    g.party[0]["level"] = level
    if setup:
        setup(g)
    g.sync()
    run = mcp_on(g)
    r = run(item, count=99)
    assert (r["status"], r["used"], r["stopped"]) == (status, used, stopped), r
    assert len(bag) - len(g.bag[0]) == gone == len(run.events("item_used"))
    assert r["qty"] == {"before": len(bag), "after": len(g.bag[0])}
    if status == "interrupted" and stopped != "learn_move":          # refused before it was spent: the hint says both
        assert f"used {used} of 99" in r["hint"], r


def test_every_use_is_checked_by_the_rules_not_only_the_first(mcp_on):
    g = candies(5, level=13)
    run = mcp_on(g)
    checked = []
    run.rec.engine.check = lambda tool, args, s, emit=None, on=run.rec.engine.check: (
        checked.append((tool, s.party[0].level)) or on(tool, args, s, emit))
    r = run(count=5)
    assert checked == [("use_item", 13), ("use_item", 14), ("use_item", 15)] and "level cap 15" in r["hint"], r
    assert spent(g) == 2 and [d["reason"] for *_, d in run.events("goal_end")] == ["used", "used", "rule_blocked"]


@pytest.mark.parametrize("n", [0, 1])
@pytest.mark.parametrize("row", [False, True])
def test_no_item_goes_out_in_a_battle_that_is_on_or_starts_between_two_uses(mcp_on, n, row):
    g = stay_game() if row else candies(5)
    run = row_on(mcp_on, g, fact=ROW if row else None)
    if n:
        on = run.rec.around

        def around(*a):
            out = on(*a)
            run.mode = "battle"
            return out
        run.rec.around = around
    else:
        run.mode = "battle"
    r = run(count=3)
    assert (r["used"], r["stopped"], g.party[0]["level"], g.bag[0].count(102)) == (n, "not_in_overworld", 5 + n, 5 - n), r
    pressed = list(g.log)
    assert "menus open from the overworld only" in r["hint"] and run.mcp._get_ctx()[2]._row is None
    assert run(count=2)["stopped"] == "not_in_overworld" and g.log == pressed          # no B into the battle
    assert r["status"] == ("interrupted" if n else "failed") and len(run.events("item_used")) == n


def test_count_on_an_item_that_is_not_repeatable_uses_it_once(mcp_on, monkeypatch):
    monkeypatch.setitem(ITEMS, 880, {"id": 880, "name": "Gift Box", "pocket": "Items", "field_use": 4, "field_use_func": "0x1"})
    for i in (900, 901):
        monkeypatch.setitem(ITEMS, i, {"id": i, "name": f"Fossil {i}", "pocket": "Items", "field_use": 4, "field_use_func": "0x2"})
    g = UseGame(bag={0: [880, 880, 880]})
    r = mcp_on(g, "box")("Gift Box", count=3)
    assert (r["status"], r["used"], len(g.bag[0]), keys(g, "ctx").count("A")) == ("done", 1, 2, 1) and r["stopped"], r
    g = UseGame(bag={0: [28], 1: [289, 289]})                          # a TM the Pokemon knows after the first use
    after_use(g, 1, lambda: setattr(g, "on_puse", lambda k, on=g.on_puse: on(k) if k != "A" else setattr(
        g, "msg", "M0 already knows Fire Punch.")))
    r = mcp_on(g, "tm")("TM01", count=2)
    assert (r["used"], len(g.bag[1]), g.party[0]["moves"]) == (1, 1, [33, 7, 0, 0]) and r["stopped"], r


def test_count_says_what_a_use_that_is_not_reported_as_used_did(mcp_on, monkeypatch):
    """A use the game did not confirm and a bike got on count as one use, and stop with their own word."""
    from pipeline.mcp_server import _use_many
    monkeypatch.setitem(ITEMS, 880, {"id": 880, "name": "Gift Box", "pocket": "Items", "field_use": 4, "field_use_func": "0x1"})
    g = UseGame(bag={0: [880, 880]})
    g.use_up = lambda: None
    r = mcp_on(g, "box")("Gift Box", count=3)
    assert (r["status"], r["used"], r["stopped"], r["bag_changes"]) == ("done", 1, "used_unverified", {}), r
    r = _use_many(lambda: {"status": "done", "reason": "got_on", "steps": 1}, 3)
    assert (r["status"], r["used"], r["stopped"]) == ("done", 1, "got_on"), r
    r = _use_many(lambda: {"status": "failed", "reason": "not_closed", "bag_changes": {"Gift Box": {"before": 2, "after": 1}}}, 3)
    assert (r["status"], r["used"], r["stopped"]) == ("failed", 1, "not_closed"), r


# -- shorter menu waits: a screen that changes late or early ------------------------------------------------
class LateGame(UseGame):
    """Counts frames: a press acts ``late[(key, screen)]`` frames after it goes down (``late[None]`` for the others);
    presses made meanwhile wait their turn, so one press too many lands on the next screen."""

    def __init__(self, late, **kw):
        self.late, self.now, self.queue = late, 0, []
        super().__init__(**kw)

    def _tick(self, n):
        for _ in range(n):
            self.now += 1
            while self.queue and self.queue[0][0] <= self.now:
                getattr(self, "on_" + self.screen)(self.queue.pop(0)[1])
                self.sync()

    def advance(self, n):
        self._tick(n)
        return super().advance(n)

    def press(self, seq):
        k = seq[0].keys[0]
        self.log.append((k, self.screen))
        self.queue.append((self.now + self.late.get((k, self.screen), self.late.get(None, 1)), k))
        self._tick(seq[0].hold + seq[0].release)
        return 0


SLOW = [("Down", "puse"), ("Down", "bag"), ("A", "ctx"), ("A", "puse"), ("B", "puse"), ("B", "bag"), ("B", "start"),
        ("Start", "over")]


@pytest.mark.parametrize("late", [{None: n} for n in (1, 24, 30, 40)] + [{k: n} for k in SLOW for n in (30, 52, 60, 100, 200)],
                         ids=str)
def test_a_screen_that_changes_late_never_spends_a_second_candy_or_feeds_another_pokemon(late):
    g = LateGame(late, bag={0: [28, 43, 102, 102, 102]})
    g.party.append(dict(g.party[0], p=0x2000))
    g.party = [dict(m, moves=list(m["moves"]), pp=list(m["pp"])) for m in g.party]
    g.sync()
    ex = make_exec(g)
    for n in (1, 2):
        r = ex.use_item("Rare Candy", 2)
        g._tick(300)                                                  # what was still under way lands now
        used = (r["status"], r["reason"]) == ("done", "used")
        assert [m["level"] for m in g.party] == [5, 5 + (n if used else n - 1), 5], r
        assert g.bag[0].count(102) == 3 - (n if used else n - 1) and g.screen == "over" and g.bad == [], r
        if not used:
            assert r["status"] in ("failed", "interrupted") and 200 in late.values(), r      # every wait covers 100 frames
            break


@pytest.mark.parametrize("stuck", [("Start", "over"), ("Down", "bag"), ("Down", "puse"), ("B", "start")], ids=str)
def test_a_screen_that_never_changes_is_a_failure_not_a_done(mcp_on, stuck):
    g = UseGame(bag={0: [28, 102, 102, 102]})
    on = getattr(g, "on_" + stuck[1])
    setattr(g, "on_" + stuck[1], lambda k: None if k == stuck[0] else on(k))
    run = mcp_on(g)
    r = run(slot=1, count=3)
    n = int(stuck[0] == "B")                                          # only the closing B comes after the use
    assert r["status"] in ("failed", "interrupted") and (r["used"], g.party[1]["level"]) == (n, 5 + n), r
    assert r["stopped"] in ("menu_desync", "not_closed") and g.bag[0].count(102) == 3 - n and not g.bad
    assert len(run.events("item_used")) == n and len(run.events("goal_end")) == 1


def test_the_shorter_waits_press_the_same_keys_in_less_time():
    g = LateGame({}, bag={0: [28, 102]})
    assert make_exec(g).use_item("Rare Candy", 2)["reason"] == "used"
    assert [k for k, _ in g.log] == ["Start", "Up", "Up", "A", "Down", "A", "A", "Down", "A", "B", "B", "B"]
    assert g.now <= 1000                                              # 1088 with the fixed waits


# -- a counted use on a ROM that keeps the party screen open (mechanics.item_use_row) -------------------------
ROW = {"screen": "party_menu", "texts": ["Choose a POKéMON.", "Choose POKéMON or CANCEL."]}


class StayGame(LateGame):
    """After an item that is still in the bag, the party screen turns ``pages`` pages and asks for the next Pokémon."""

    def __init__(self, late=None, ask="Choose a POKéMON.", **kw):
        self.ask, self.pages, self.keep = ask, 0, True
        super().__init__(late or {}, **kw)

    def use_up(self):
        cur = self.bcur
        super().use_up()
        self.bcur = cur if self.keep else 0

    def on_puse(self, k):
        if self.pages:
            self.pages -= k in ("A", "B")
            if not self.pages:
                self.msg = self.ask
            return
        n = len(self.bag[self.pocket])
        super().on_puse(k)
        if self.screen == "puse" and k == "A" and len(self.bag[self.pocket]) < n and self.item in self.bag[self.pocket]:
            self.pages = 3


def stay_game(n=5, level=5, **kw):
    g = StayGame(bag={0: [28] + [102] * n}, **kw)
    g.party[0]["level"] = level
    g.sync()
    return g


def row_on(mcp_on, g, name="a", fact=ROW):
    run = mcp_on(g, name)
    if fact is not None:
        run.mcp._get_ctx()[1].mechanics["item_use_row"] = fact
    return run


def opened(g):
    return [k for k, _ in g.log].count("Start")


def test_a_row_stays_in_the_menu_and_logs_what_single_uses_log(mcp_on):
    one, many = stay_game(), stay_game()
    a = row_on(mcp_on, one, "single")
    for _ in range(4):
        assert a()["reason"] == "used"
    b = row_on(mcp_on, many, "many")
    r = b(count=4)
    assert (r["status"], r["used"], r["stopped"], r["qty"]) == ("done", 4, None, {"before": 5, "after": 1}), r
    kinds = ("item_used", "level_up", "goal_start")
    assert "menu_open" not in r and [e[1:] for e in b.events(*kinds)] == [e[1:] for e in a.events(*kinds)]
    assert [d["reason"] for *_, d in b.events("goal_end")] == ["used"] * 4 and len(b.events("item_used")) == 4
    assert (opened(one), opened(many)) == (4, 1) and many.party[0]["level"] == 9 and many.party[1]["level"] == 5
    assert many.screen == "over" and not many.bad and many.now < one.now * 0.6


@pytest.mark.parametrize("fact", [None, {}, {"screen": "bag", "texts": ROW["texts"]}, {"screen": "party_menu"}], ids=str)
def test_a_rom_without_the_fact_uses_one_by_one_as_single_calls_do(mcp_on, fact):
    one, many = stay_game(), stay_game()
    a = row_on(mcp_on, one, "single", fact)
    for _ in range(3):
        a()
    b = row_on(mcp_on, many, "many", fact)
    assert b(count=3)["used"] == 3
    assert many.log == one.log and many.now == one.now and opened(many) == 3 and b.events() == a.events()


def test_a_row_stops_at_a_learn_question_with_nothing_pressed_on_it(mcp_on):
    g = stay_game()
    _learns(g)
    r = row_on(mcp_on, g)(count=5)
    assert (r["status"], r["used"], r["stopped"]) == ("interrupted", 2, "learn_move"), r
    assert g.screen == "yn" and g.fq == "q" and not g.bad and opened(g) == 1 and g.party[0]["level"] == 7


def test_a_row_stops_at_the_cap_and_closes_the_menu(mcp_on):
    g = stay_game(level=13)
    run = row_on(mcp_on, g)
    r = run(count=5)
    assert (r["status"], r["used"], r["stopped"], g.party[0]["level"]) == ("interrupted", 2, "rule_blocked", 15), r
    assert g.screen == "over" and opened(g) == 1 and "used 2 of 5" in r["hint"]
    assert [d["reason"] for *_, d in run.events("goal_end")] == ["used", "used", "rule_blocked"]


def test_a_row_stops_at_an_evolution_with_the_menu_closed(mcp_on):
    g = stay_game()
    _evolves(g)
    r = row_on(mcp_on, g)(count=5)
    assert (r["status"], r["used"], r["stopped"], g.screen) == ("done", 2, "evolution", "over"), r


@pytest.mark.parametrize("change", ["unknown text", "bag cursor moved"])
def test_a_row_closes_and_reopens_when_the_screen_is_not_the_known_one(mcp_on, change):
    g = stay_game(**({"ask": "Pick one."} if change == "unknown text" else {}))
    g.keep = change == "unknown text"
    r = row_on(mcp_on, g)(count=3)
    assert (r["status"], r["used"], opened(g), g.screen) == ("done", 3, 3, "over"), r
    assert g.party[0]["level"] == 8 and g.bag[0] == [28, 102, 102] and not g.bad


def test_a_row_reports_no_effect_and_ends_in_the_overworld(mcp_on):
    g = StayGame(bag={0: [28] * 5})                                     # 10 of 20 HP: the first Potion fills it
    _full_hp(g)
    r = row_on(mcp_on, g)("Potion", count=5)
    assert (r["status"], r["used"], r["stopped"], len(g.bag[0]), g.screen) == ("interrupted", 1, "no_effect", 4, "over"), r


def test_a_bridge_error_before_the_next_press_of_a_row_closes_the_menu(mcp_on, monkeypatch):
    from pipeline.exec.menus import MenuDriver
    g = stay_game()
    run, on, seen = row_on(mcp_on, g), MenuDriver.party_cursor_to, []

    def cursor(self, *a, **k):
        seen.append(1)
        if len(seen) == 2:
            raise TimeoutError("socket")
        return on(self, *a, **k)
    monkeypatch.setattr(MenuDriver, "party_cursor_to", cursor)
    g.ping = lambda: None
    r = run(count=4)
    assert (r["used"], r["stopped"], g.screen, g.party[0]["level"]) == (1, "bridge_error", "over", 6), r


@pytest.mark.parametrize("late", [{None: n} for n in (24, 40)] + [{k: n} for k in SLOW for n in (52, 100, 200)], ids=str)
def test_a_late_screen_in_a_row_never_feeds_another_pokemon_or_loses_count(mcp_on, late):
    g = stay_game(late=late)
    g.party[1:] = [dict(g.party[0], p=0x2000 + i, moves=[33, 0, 0, 0], pp=[10, 0, 0, 0]) for i in range(2)]
    g.sync()
    r = row_on(mcp_on, g)(slot=1, count=3)
    g._tick(300)
    n = 5 - g.bag[0].count(102)
    assert [m["level"] for m in g.party] == [5, 5 + n, 5] and r["used"] == n and g.bag[0].count(28) == 1 and not g.bad, r
    assert n == 3 or 200 in late.values(), r


def _after_second_use(g, act):
    """``act()`` once the second use of a row has turned its pages: the party screen asks for the next one."""
    on, uses = g.on_puse, []

    def press(k):
        was = g.pages
        on(k)
        if was and not g.pages:
            uses.append(1)
            if len(uses) == 2:
                act()
    g.on_puse = press


def test_an_unknown_error_in_a_row_closes_the_menu_and_is_the_one_reported(mcp_on, monkeypatch):
    from pipeline.exec.menus import MenuDriver
    g = stay_game()
    run, on, seen = row_on(mcp_on, g), MenuDriver.party_cursor_to, []

    def cursor(self, *a, **k):
        seen.append(1)
        if len(seen) == 2:
            raise KeyError("a bug in the second use")
        return on(self, *a, **k)
    monkeypatch.setattr(MenuDriver, "party_cursor_to", cursor)
    with pytest.raises(KeyError, match="a bug in the second use"):
        run.mcp.use_item("Rare Candy", 0, count=4)
    assert g.screen == "over" and g.party[0]["level"] == 6 and run.mcp._get_ctx()[2]._row is None


def test_a_row_that_can_neither_go_on_nor_close_says_so_and_counts_its_presses(mcp_on):
    g = stay_game()

    def stuck():
        g.msg, g.on_puse = "Something else.", lambda k: None
        g.sync()
    run = row_on(mcp_on, g)
    ex = run.mcp._get_ctx()[2]
    real = ex._row_open
    ex._row_open = lambda *a: (stuck(), real(*a))[1]                       # changes between two uses
    r = run(count=3)
    assert (r["status"], r["used"], r["reason"], r["stopped"]) == ("interrupted", 1, "not_closed", "not_closed"), r
    assert "close it by hand" in r["hint"] and "nothing pressed" not in r["hint"] and r["steps"] == len(g.log)


@pytest.mark.parametrize("ask, mode, left", [("Pick one.", "unknown", False), ("Choose a POKéMON.", "dialogue", True)])
def test_the_menu_counts_as_left_open_only_by_the_text_on_screen(ask, mode, left):
    g = stay_game(ask=ask)
    ex, real = make_exec(g), state
    ex.profile.mechanics["item_use_row"] = ROW

    def read():
        s = real(g)
        s.mode = mode if g.log else s.mode                                 # misread as soon as something was pressed
        return s
    ex._state = read
    r = ex.use_item("Rare Candy", 1, stay=True)
    assert r["reason"] == "used" and bool(r.get("menu_open")) is left and (ex._row is not None) is left
    assert g.screen == ("puse" if left else "over")


def test_a_row_stopped_at_the_cap_whose_menu_does_not_close_is_not_closed_in_every_field(mcp_on):
    g = stay_game(level=13)
    _after_second_use(g, lambda: setattr(g, "on_puse", lambda k: None))
    r = row_on(mcp_on, g)(count=5)
    assert (r["status"], r["used"], r["reason"], r["stopped"]) == ("failed", 2, "not_closed", "not_closed"), r
    assert "level cap 15" in r["hint"] and ". The menu did not close with B" in r["hint"] and ".." not in r["hint"]


def test_one_bridge_error_anywhere_in_a_reopen_leaves_no_menu_open_untold():
    """The party screen changed after use 1, so use 2 closes and reopens; the state calls the open start menu "dialogue"."""
    seen, k, fired = set(), 0, True
    while fired:
        k += 1
        g, fired, calls = stay_game(2), False, [None]
        ex = make_exec(g)
        ex.profile.mechanics["item_use_row"] = ROW

        def call(on):
            def f(*a, **kw):
                nonlocal fired
                if calls[0] is not None:
                    calls[0] += 1
                    if calls[0] == k:
                        fired = True
                        seen.add(g.screen)
                        raise TimeoutError("socket")
                return on(*a, **kw)
            return f

        def read():
            s = state(g)
            s.mode = "dialogue" if g.screen == "start" else s.mode
            return s
        g.ping = lambda: None
        for name in ("read", "read_many", "press", "advance"):
            setattr(g, name, call(getattr(g, name)))
        ex._state = call(read)
        assert ex.use_item("Rare Candy", 1, stay=True).get("menu_open")
        g.msg = "Something else."
        g.sync()
        n, d, on = len(g.log), ex.menus, ex._open_item_menu
        n0 = d.presses

        def opened_again(*a, **kw):                                   # up to the open item menu: what follows is any use's
            on(*a, **kw)
            calls[0] = None
        ex._open_item_menu, calls[0] = opened_again, 0
        try:
            out = ex.use_item("Rare Candy", 1)
        except TimeoutError as e:                                     # the MCP layer's _guard
            out = {"error": str(e)}
        out = ex.end_row(out)
        assert g.screen == "over" or "by hand" in out.get("hint", ""), (k, g.screen, out)
        assert out.get("steps", 0) == d.presses - n0 and len(g.log) - n <= d.presses - n0, (k, out)
        assert ex._row is None and g.party[1]["level"] == 5 and not g.bad
    assert {"puse", "bag", "start", "over", "ctx"} <= seen, seen


def test_a_row_whose_menu_became_a_learn_question_gets_no_b():
    g = stay_game()
    ex = make_exec(g)
    ex.profile.mechanics["item_use_row"] = ROW
    assert ex.use_item("Rare Candy", 1, stay=True).get("menu_open")
    g.msg = "Delete a move to make room for Ember?"
    g.sync()
    n = len(g.log)
    r = ex.end_row(ex.use_item("Rare Candy", 1))
    assert (r["reason"], len(g.log), r["steps"]) == ("not_closed", n, 0) and "by hand" in r["hint"], r


# -- two items with one name ---------------------------------------------------------------------------------------
def _twin(monkeypatch, of, iid):
    monkeypatch.setitem(ITEMS, iid, {**ITEMS[of], "id": iid})


@pytest.mark.parametrize("carried, picked", [
    ([28], 28), ([1028], 1028), ([28, 1028], 28),       # one of them; both, equal stacks: the lower id
    ([], 28), (None, 28),                               # neither, bag unread
])
def test_of_two_items_with_one_name_the_carried_one_is_meant(monkeypatch, carried, picked):
    _twin(monkeypatch, 28, 1028)
    ex = make_exec(UseGame(bag={0: carried or []}))
    if carried is None:
        ex._read_bag = lambda: {"Items": "not_discovered"}
    assert ex._find_item("potion")[0]["id"] == picked
    assert ex._find_item("Ether")[0]["id"] == 49
    assert ex._find_item("Potiom") == (None, ["potion"])


@pytest.mark.parametrize("carried", [28, 1028])
def test_use_item_and_use_repel_take_the_carried_twin(monkeypatch, carried):
    _twin(monkeypatch, 28, 1028)
    r = make_exec(UseGame(bag={0: [carried]})).use_item("Potion", 1)
    assert (r["status"], r["qty"]) == ("done", {"before": 1, "after": 0}), r
    _twin(monkeypatch, 114, 1114)
    repel = 114 if carried == 28 else 1114
    r = make_exec(UseGame(bag={0: [repel]})).use_repel("Repel")
    assert (r["status"], r["item_event"]["item_id"]) == ("done", repel), r
