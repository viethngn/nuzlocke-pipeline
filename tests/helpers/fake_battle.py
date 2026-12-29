"""A scripted fake battle for the battle actor tests.

`FakeBattle` is a state machine over named screens ("nodes"). Each node says what the RAM shows
(gMain.callback2, the battle controller function, the text buffers, cursor values) and what each key
does. It serves `read_many`/`read`, `press`, `advance` like EmuClient, records every key pressed, and
counts any key that a node does not handle in `unexpected` (tests assert it stays empty).

Node fields (all optional except `on`-less nodes just ignore keys into `unexpected`):
  cb2     "battle" | "over" | "evo" | "dex" | "party" | "forget" | "bag" | "mystery"   (default battle)
  ctrl    "busy" | "act" | "move" | "yesno"                                             (default busy)
  ctrls   {battler: ctrl kind}: per-battler controllers (doubles); kinds add "tgt" | "show" | "showf" | "psel"
  text    battle text buffer; vartext = gStringVar4
  on      {key: node name | callable(fake) -> node name | None}
  auto    (frames, node): move on after that many frames at the node
  cursor  {"name": "act"|"move"|"forget"|"pocket"|"bagcur"|"act2"|"move2"|"tgt",
           "kind": "grid"|"list"|"hlist"|"ring"|"battler", "valid": [...], "min": 0, "max": 4, "ring": [...]}
          - directional keys move the named value; "battler" cycles over `ring` (battler ids) on all four arrows
  set     {name: value} applied on entry
  printer ROM offset in gTextPrinters[0].currentChar while at the node (the party menu's refusal text)
  pwait   the message window's printer (the entry after sTempTextPrinter at PRINTERS) is active and waiting for A;
          or its (active, state) bytes, e.g. b"\x01\x00" while it prints
  gmode / gtext  what the (injected) overworld reader reports once the overworld is stable
  deaf    frames after entry during which keys are recorded but do nothing (a screen still fading in)
  party   the party (list of mon dicts) from entry on (the game wrote a learned move)
The forget screen's cursor ("forget") is one EWRAM byte: at FORGET, or, with `stale_forget=True`, at SUMBLK while the
field-learned FORGET address reads 0 whatever the screen shows (tides-04: the summary struct moves with the heap).
ANIM is a byte that changes by itself every 30 frames (an animated tile). REDRAW holds tile/window bytes redrawn with
the highlighted row (row % 2, min(row, 1), row % 2 + 3): each follows a single Down/Up, none two steps. A read of a whole EWRAM chunk (a snapshot)
is composed from every mapped block, zeros elsewhere (on the forget screen only).
"""

from __future__ import annotations

import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.seats import BATTLE_TYPE_INGAME_PARTNER, BATTLE_TYPE_MULTI
from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.charmap import encode_text
from pipeline.rom.profile import Profile, Symbol
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.helpers.mon_builder import build_party_mon

OVER, BATTLE = 0x08001001, 0x08002001
CB2 = {"over": OVER, "battle": BATTLE, "evo": 0x08004001, "dex": 0x08005001, "party": 0x08006001,
       "forget": 0x08007001, "bag": 0x08008001, "naming": 0x08009001, "mystery": 0x0800F001}
MODE_NAME = {"over": "overworld", "battle": "battle", "evo": "evolution", "dex": "pokedex",
             "party": "party_menu", "forget": "move_forget", "bag": "bag", "naming": "naming_screen"}
ACT, MOVE, YESNO, BUSY = 0x0805CD35, 0x0805D5CD, 0x0805E001, 0x0805B001
TGT, SHOW, SHOWF, PSEL = 0x0805F001, 0x08060001, 0x08061001, 0x08062001
CTRL_VAL = {"act": ACT, "move": MOVE, "yesno": YESNO, "busy": BUSY, "tgt": TGT, "show": SHOW, "showf": SHOWF,
            "psel": PSEL}
LAY = {"species": 0, "attack": 2, "defense": 4, "speed": 6, "spAttack": 8, "spDefense": 10,
       "moves": 12, "ivs": 20, "statStages": 24, "ability": 32, "types": 34, "pp": 37,
       "hp": 42, "level": 44, "maxHP": 46, "item": 48, "nickname": 50, "personality": 76,
       "status1": 80, "status2": 84, "otId": 88, "stats": 2}
STRIDE = 0x60
BM, GMAIN, CTRL, ACURS, MCURS, TEXT = 0x02000360, 0x03001000, 0x03002244, 0x02000834, 0x02000838, 0x020000CC
VAR4, FLAGS, PARTY, COUNT, FORGET = 0x02021000, 0x02023364, 0x02024284, 0x02024029, 0x02037000
BAGPOS, SB1PTR, SB2PTR, SB1, SB2 = 0x02038000, 0x03005D8C, 0x03005D90, 0x02025000, 0x02024F00
BAG_OFF, KEY_OFF = 0x40, 0xAC
LOCK = 0x03005644
SUMBLK, ANIM, REDRAW = 0x0203040C, 0x0200B300, 0x0202AF5D   # battle cursor; animated byte; row redraw
TCUR = 0x02000840  # gMultiUsePlayerCursor (doubles profiles only)
ENEMY = 0x02024744
# party menu: gPartyMenu.slotId (u8, then slotId2) at PCUR, the heap PartyMenuInternal pointer 13 bytes before it
PCUR, SMENU, GWIN, HEAP, SUB_TBL, STRINGS = 0x02019E6D, 0x02018AD4, 0x0203B9C0, 0x0202D6F0, 0x2200, 0x1000
SUB_TEXTS = {0: "SUMMARY", 1: "SWITCH", 7: "CANCEL", 8: "ITEM", 12: "ENTER", 13: "NO ENTRY", 14: "CANCEL",
             15: "SHIFT", 16: "SEND OUT"}
# the battle bag's Items pocket (tab 0) in SaveBlock1, gTextPrinters, and "It won't have any effect." in the fake ROM
ITEMS_OFF, PRINTERS, WONT = 0x200, 0x02020000, 0x3001
# the battle script's yes/no state (profiles with script=True): instruction pointer, gBattleCommunication, learnMoveState,
# and the ROM byte the pointer reads; a node's "script": (opcode, state, cursor), else opcode 0 (no box)
INSTR, COMM, LEARNST, CMD = 0x0203F000, 0x0203F010, 0x0203F020, 0x08F00000
OPS = {"yesnobox": 0x67, "yesnoboxlearnmove": 0x5A, "yesnoboxstoplearningmove": 0x5B, "trygivecaughtmonnick": 0xF3}
# id: (name, pocket, battle_usage, field_use = ItemInfo.type)
ITEMS = {4: ("Poké Ball", 2, 8, 4), 3: ("Great Ball", 2, 8, 4), 28: ("Potion", 1, 1, 1), 33: ("Revive", 1, 9, 1),
         121: ("X Attack", 1, 4, 4), 49: ("Ether", 1, 10, 5), 95: ("Nugget", 1, 0, 0)}


def sym(a, n=4):
    return Symbol(addr=a, size=n, evidence=["t"])


def make_pm_rom() -> RomImage:
    """ROM bytes holding the party submenu's {text ptr, func ptr} table and its strings."""
    rom, pos = bytearray(0x4000), STRINGS
    for i in range(17):
        raw = encode_text(SUB_TEXTS.get(i, "OTHER"))
        pos += 4
        rom[pos:pos + len(raw)] = raw
        struct.pack_into("<II", rom, SUB_TBL + 8 * i, ROM_BASE + pos, ROM_BASE + 0x100 + 2 * i + 1)
        pos += len(raw)
    raw = encode_text("It won't have any effect.")
    rom[WONT - 1] = 0xFF
    rom[WONT:WONT + len(raw)] = raw
    return RomImage.from_bytes(bytes(rom))


def make_profile(known=("over", "battle"), *, yes_no=False, forget_cursor=False, bag=False,
                 trainer_flags=True, party_menu=False, items=False, doubles=False, show=False, partner_menu=False,
                 printers=False, script=False, **kw) -> Profile:
    ncur = 4 if doubles else 1
    s = {"gBattleMons": sym(BM, 384), "gMain": sym(GMAIN, 1084), "gBattlerControllerFuncs": sym(CTRL, 16),
         "gActionSelectionCursor": sym(ACURS, ncur), "gMoveSelectionCursor": sym(MCURS, ncur),
         "gDisplayedStringBattle": sym(TEXT, 400), "gStringVar4": sym(VAR4, 400),
         "gPlayerParty": sym(PARTY, 600), "gPlayerPartyCount": sym(COUNT, 1), "gEnemyParty": sym(ENEMY, 4)}
    if trainer_flags:
        s["gBattleTypeFlags"] = sym(FLAGS, 4)
    if forget_cursor:
        s["gMoveForgetCursor"] = sym(FORGET, 1)
    layouts = {"BattlePokemon": dict(LAY), "BattlePokemon.stride": STRIDE}
    if doubles:
        s["gMultiUsePlayerCursor"] = sym(TCUR, 1)
    if party_menu or partner_menu:  # partner_menu: the party menu a partner battle opens to choose three
        s.update({"gPartyMenuCursor": sym(PCUR, 1), "sMenu": sym(SMENU, 12), "gWindows": sym(GWIN, 384),
                  "sPartyMenuInternal": sym(PCUR - 13, 4)})
        layouts["FieldMenus"] = {"party_submenu_items_table": ROM_BASE + SUB_TBL}
        layouts["PartyMenuInternal"] = {"actions": 15}
    if bag:
        # struct BagPosition: pocket at +5, cursorPosition[5] at +8, scrollPosition[5] at +18
        s.update({"gBagPosition": sym(BAGPOS, 28), "gBagPosition.pocket": sym(BAGPOS + 5, 1),
                  "gBagPosition.cursor": sym(BAGPOS + 12, 2), "sMenu": sym(SMENU, 12), "sLockFieldControls": sym(LOCK, 1),
                  "gSaveBlock1Ptr": sym(SB1PTR), "gSaveBlock2Ptr": sym(SB2PTR),
                  "sb1.bagPokeBalls": sym(BAG_OFF), "sb2.encryptionKey": sym(KEY_OFF)})
        layouts["Bag"] = {"balls_pocket": 2, "balls_slots": 8}
    if items:
        s["gTextPrinters"] = sym(PRINTERS, 32 * 0x24)
        layouts["Bag"]["pockets"] = {"Items": {"index": 0, "offset": ITEMS_OFF, "slots": 8}}
    sigs = {"act": ACT, "move": MOVE}
    battle_sigs = {"action_menu": ACT, "move_menu": MOVE}
    if yes_no:
        battle_sigs["yes_no"] = YESNO
    if doubles:
        battle_sigs.update(target_picker=TGT, party_select=PSEL)
    if show:
        battle_sigs.update(show_targets=SHOW, show_field=SHOWF)
    mech = {"battle_text_wait": {"kind": "verified", "printer": f"0x{PRINTERS + 0x24:08X}",
                                 "evidence": ["t"]}} if printers else {}
    if script:
        s.update({"gBattlescriptCurrInstr": sym(INSTR), "gBattleCommunication": sym(COMM, 2),
                  "gBattleScripting.learnMoveState": sym(LEARNST, 1)})
        mech["battle_prompts"] = {"opcodes": dict(OPS), "text_opcodes": {"endselectionscript": 0x44},
                                  "state": {k: "gBattleScripting.learnMoveState" if "learn" in k
                                            else "gBattleCommunication+0" for k in OPS}, "evidence": ["t"]}
    return Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols=s,
                   mode_signatures={MODE_NAME[k]: CB2[k] for k in known},
                   layouts=layouts, battle_signatures=battle_sigs, mechanics=mech, **kw)


def bmon(species=255, level=5, hp=18, max_hp=20, moves=(10, 45, 0, 0), pp=(32, 40, 0, 0), name="Hotwings",
         types=(11, 11, 10), personality=0x12345603):
    b = bytearray(STRIDE)
    struct.pack_into("<H", b, 0, species)
    for k, v in zip(("attack", "defense", "speed", "spAttack", "spDefense"), (11, 9, 12, 13, 10)):
        struct.pack_into("<H", b, LAY[k], v)
    for i, m in enumerate(moves):
        struct.pack_into("<H", b, LAY["moves"] + 2 * i, m)
    b[LAY["statStages"]:LAY["statStages"] + 8] = bytes((6,) * 8)
    struct.pack_into("<H", b, LAY["ability"], 66)
    b[LAY["types"]:LAY["types"] + 3] = bytes(types)
    b[LAY["pp"]:LAY["pp"] + 4] = bytes(pp)
    struct.pack_into("<H", b, LAY["hp"], hp)
    b[LAY["level"]] = level
    struct.pack_into("<H", b, LAY["maxHP"], max_hp)
    b[LAY["nickname"]:LAY["nickname"] + 12] = encode_text(name).split(b"\xff")[0].ljust(12, b"\xff")
    struct.pack_into("<I", b, LAY["personality"], personality)
    return bytes(b)


class FakeTables:
    """Just enough RomTables for read_battle and the actor."""
    move_names = {}
    rom = make_pm_rom()

    def species(self, i): return NS(name=f"Sp{i}", gender_ratio=255)
    def move(self, i): return NS(name=self.move_names.get(i, f"Mv{i}"), type=11, category=1, power=40, accuracy=100, effect_name="EFFECT_HIT")
    def ability(self, i): return NS(name=f"Ab{i}")
    def item(self, i):
        name, pocket, usage, ftype = ITEMS.get(i, (f"It{i}", 1, 0, 0))
        return NS(name=name, pocket=pocket, battle_usage=usage, field_use=ftype)

    def item_id(self, name): return next((i for i, v in ITEMS.items() if v[0].lower() == name.lower()), None)

    def move_id(self, name):
        return next((i for i, n in self.move_names.items() if n.lower() == name.lower()), None)

    def evolutions(self, sid): return []


def pad(text: str, n: int = 400) -> bytes:
    return encode_text(text).ljust(n, b"\xff")


class FakeBattle:
    lag = 0            # frames the game runs on at each read outside a batch, as the real bridge lets it
    batching, step = False, None      # inside `batch`; the whole KeyPress whose chunk is played

    def __init__(self, nodes: dict, start: str, *, party=None, player=None, foe=None, trainer=False,
                 vals=None, bag=None, double=False, items=None, ally=None, foe2=None, partner=False):
        self.nodes, self.cur = nodes, start
        self.player = player if player is not None else bmon(255)
        self.foe = foe if foe is not None else bmon(263, name="Wurmple")
        self.party = party if party is not None else [dict(nickname="HOTWINGS", species=255, moves=(10, 45, 0, 0),
                                                           pp=(32, 40, 0, 0), hp=18, max_hp=20, level=5,
                                                           personality=0x11111111)]
        self.ally, self.foe2 = ally, foe2      # battlers 2 and 3 (bmon bytes); None = empty position
        self.trainer, self.double, self.partner = trainer, double, partner
        self.vals = {"act": 0, "move": 0, "forget": 0, "pocket": 0, "bagcur": 0, "bagscroll": 0, "pcur": 0, "scur": 0,
                     "icur": 0, "act2": 0, "move2": 0, "tgt": 0, **(vals or {})}
        self.bag = bag
        self.items = items              # [(item id, qty)]: the Items pocket
        self.stale_forget = False
        self.frame = 0
        self.timer = 0
        self.presses: list[tuple[str, str]] = []
        self.holds: list[tuple[str, str, int, int]] = []     # (node, key, hold, release) of every press
        self.unexpected: list[tuple[str, str]] = []
        self.visited: list[str] = [start]
        self.reads = 0
        self._apply_set()

    # -- state machine
    @property
    def node(self) -> dict:
        return self.nodes[self.cur]

    def _apply_set(self):
        for k, v in self.node.get("set", {}).items():
            self.vals[k] = v

    def _enter(self, name: str):
        self.cur, self.timer = name, 0
        if "party" in self.nodes[name]:
            self.party = self.nodes[name]["party"]
        if self.nodes[name].get("active"):            # a switch took effect: battler 0 is now this personality
            self.player = bmon(personality=self.nodes[name]["active"])
        self.visited.append(name)
        self._apply_set()

    def _move_cursor(self, key: str, cur: dict) -> bool:
        name, kind = cur["name"], cur.get("kind", "list")
        v = self.vals[name]
        if kind == "grid":
            valid = set(cur.get("valid", range(4)))
            row, col = divmod(v, 2)
            nv = v
            if key == "Right" and col == 0 and v + 1 in valid:
                nv = v + 1
            elif key == "Left" and col == 1:
                nv = v - 1
            elif key == "Down" and row == 0 and v + 2 in valid:
                nv = v + 2
            elif key == "Up" and row == 1:
                nv = v - 2
            elif key not in ("Up", "Down", "Left", "Right"):
                return False
            self.vals[name] = nv
            return True
        if kind in ("ring", "battler"):         # wraps; the party menu: slots 0..n-1 [CONFIRM (6)] then CANCEL (7)
            ring = cur["ring"]
            fwd, back = ("Down", "Right"), ("Up", "Left")
            if key in (fwd + back if kind == "battler" else ("Down", "Up")):
                self.vals[name] = ring[(ring.index(v) + (1 if key in fwd else -1)) % len(ring)]
                return True
            return False
        pos, neg = ("Right", "Left") if kind == "hlist" else ("Down", "Up")
        if key == pos:
            self.vals[name] = min(v + 1, cur.get("max", 4))
            return True
        if key == neg:
            self.vals[name] = max(v - 1, cur.get("min", 0))
            return True
        return False

    def _key(self, key: str):
        node = self.node
        self.presses.append((self.cur, key))
        if self.timer < node.get("deaf", 0):
            return                                     # still fading in: the key is lost
        cur = node.get("cursor")
        for c in ([cur] if isinstance(cur, dict) else cur or []):
            if self._move_cursor(key, c):
                return
        tgt = node.get("on", {}).get(key, "__none__")
        if tgt == "__none__":
            self.unexpected.append((self.cur, key))
            return
        if callable(tgt):
            tgt = tgt(self)
        if tgt:
            self._enter(tgt)

    def _time(self, n: int):
        self.frame += n
        self.timer += n
        while True:
            a = self.node.get("auto")
            if a and self.timer >= a[0]:
                self._enter(a[1])
            else:
                break

    # -- EmuClient surface
    def press(self, seq):
        for s in seq:
            for k in s.keys:
                self.holds.append((self.cur, k, (self.step or s).hold, (self.step or s).release))
                self._key(k)
            self._time(s.hold + s.release)
        return self.frame

    def advance(self, n):
        self._time(n)
        return self.frame

    def batch(self, cmds):
        """The bridge's batch as `EmuClient.watch` sends it (the `watching` / `both_paths` fixtures)."""
        out, down, self.batching = [], None, True
        try:
            for cmd, a in cmds:
                if cmd == "read_ranges":
                    out.append([b.hex() for b in self.read_many([tuple(r) for r in a["ranges"]])])
                    continue
                keys, n = (a["seq"][0]["keys"], a["seq"][0]["hold"]) if cmd == "press" else (None, a["frames"])
                if keys and keys != down:            # a key held over several presses is one press for the game
                    self.step = self.steps.pop(0)
                    self.press([KeyPress(tuple(keys), n, 0)])
                else:
                    self.advance(n)
                down = keys
                out.append({"frame": self.frame})
        finally:
            self.batching, self.step = False, None
        return out

    def read(self, addr, n):
        return self.read_many([(addr, n)])[0]

    def _mem(self) -> dict[int, bytes]:
        n = self.node
        cb2 = CB2[n.get("cb2", "battle")]
        ctrls = [CTRL_VAL[n.get("ctrl", "busy")], 0, 0, 0]
        for b, k in n.get("ctrls", {}).items():
            ctrls[b] = CTRL_VAL[k]
        mem = {
            GMAIN: struct.pack("<II", 0, cb2) + bytes(1076),
            # HandleEndTurn_FinishBattle zeroes gBattleMons[].species before the overworld callback returns
            BM: bytes(4 * STRIDE) if cb2 == OVER else
            self.player + self.foe + (self.ally or bytes(STRIDE)) + (self.foe2 or bytes(STRIDE)),
            CTRL: struct.pack("<4I", *ctrls),
            # u8[4] per battler; a size-1 (singles) read sees battler 0 only, as before
            ACURS: bytes([self.vals["act"], 0, self.vals["act2"], 0]),
            MCURS: bytes([self.vals["move"], 0, self.vals["move2"], 0]),
            TCUR: bytes([self.vals["tgt"]]),
            TEXT: pad(n.get("text", "")), VAR4: pad(vt(self) if callable(vt := n.get("vartext", "")) else vt),
            FLAGS: struct.pack("<I", (8 if self.trainer else 0) | (1 if self.double or self.partner else 0)
                               | (BATTLE_TYPE_INGAME_PARTNER | BATTLE_TYPE_MULTI if self.partner else 0)),
            COUNT: bytes([len(self.party)]),
            ENEMY: self.foe[LAY["personality"]:LAY["personality"] + 4],
            PARTY: b"".join(build_party_mon(layout="expansion", **p) for p in self.party).ljust(600, b"\0"),
            FORGET: bytes([0 if self.stale_forget else self.vals["forget"]]),
            SUMBLK: bytes([self.vals["forget"] if self.stale_forget else 0]),
            ANIM: bytes([self.frame // 30 % 5]),
            REDRAW: bytes([(r := self.vals["forget"]) % 2, min(r, 1), r % 2 + 3]),
            # bagcur / bagscroll are the ball pocket's (2) cursor row and scroll offset; icur the Items pocket's (0) row
            BAGPOS: bytes(5) + bytes([self.vals["pocket"]]) + bytes(2) + struct.pack("<H", self.vals["icur"]) + bytes(2)
            + struct.pack("<H", self.vals["bagcur"])
            + bytes(8) + struct.pack("<H", self.vals["bagscroll"]) + bytes(4),
            LOCK: bytes(1),
            SB1PTR: struct.pack("<I", SB1), SB2PTR: struct.pack("<I", SB2),
        }
        sub = n.get("sub")                       # party submenu action ids, or None for the plain party list
        heap = bytearray(32)
        struct.pack_into("<I", heap, 0, 0x0817F2F1)
        heap[15:15 + len(sub or [])] = bytes(sub or [])
        cnt = len(sub) if sub else 2
        win = 8 if sub else 6
        gw = bytearray(384)
        for i in range(32):
            gw[12 * i] = 0xFF
        gw[12 * win:12 * win + 5] = bytes((0, 1, 17, 21, 2 * cnt))
        mem.update({PCUR - 13: struct.pack("<I", HEAP) + bytes(9) + bytes([self.vals["pcur"], 4]),
                    HEAP: bytes(heap), GWIN: bytes(gw),
                    SMENU: bytes(2) + bytes([self.vals["scur"] if sub else 0, 0, cnt - 1, win]) + bytes(6)})
        sb1, sb2 = bytearray(0x4000), bytearray(0x1000)
        struct.pack_into("<I", sb2, KEY_OFF, 0x1234ABCD)
        for i, (item, qty) in enumerate(self.bag or []):
            struct.pack_into("<HH", sb1, BAG_OFF + 4 * i, item, qty ^ 0xABCD)
        for i in range(8):
            item, qty = self.items[i] if i < len(self.items or []) else (0, 0)
            struct.pack_into("<HH", sb1, ITEMS_OFF + 4 * i, item, qty ^ 0xABCD)
        mem[SB1], mem[SB2] = bytes(sb1), bytes(sb2)
        ptr = ROM_BASE + n["printer"] if n.get("printer") else 0x02010000
        pw = n.get("pwait")
        msg = bytes(0x1B) + (b"\x01\x01" if pw is True else pw or bytes(2)) + bytes(0x24 - 0x1D)
        mem[PRINTERS] = struct.pack("<I", ptr) + bytes(0x20) + msg + bytes(30 * 0x24)
        op, state, cursor = n.get("script", (0, 0, 0))
        mem.update({INSTR: struct.pack("<I", CMD), CMD: bytes([op]), COMM: bytes([state, cursor]),
                    LEARNST: bytes([state])})
        return mem

    def read_many(self, ranges):
        self.reads += 1
        mem = self._mem()
        out = []
        for a, n in ranges:
            for base, d in mem.items():
                if base <= a and a + n <= base + len(d):
                    out.append(d[a - base:a - base + n])
                    break
            else:
                # only the forget screen serves snapshots (other tests rely on a snapshot elsewhere failing)
                if not (self.node.get("cb2") == "forget" and 0x02000000 <= a and a + n <= 0x02040000 and n >= 0x1000):
                    raise AssertionError(f"unmapped {a:#x}+{n}")
                buf = bytearray(n)                 # a snapshot chunk: every mapped block that overlaps it
                for base, d in mem.items():
                    lo, hi = max(a, base), min(a + n, base + len(d))
                    if lo < hi:
                        buf[lo - a:hi - a] = d[lo - base:hi - base]
                out.append(bytes(buf))
        if self.lag and not self.batching:
            self._time(self.lag)
        return out

    # -- helpers for tests
    def keys(self) -> list[str]:
        return [k for _, k in self.presses]

    def reader(self, c=None, p=None):
        n = self.node
        mode = n.get("gmode", "overworld")
        return NS(mode=mode, text=n.get("gtext", ""),
                  summary=lambda: {"mode": mode, "text": n.get("gtext", ""), "map": [0, 0]})


def _watch(self, seq, ranges, every):
    self.steps = [s for s in seq if s.keys]
    return EmuClient.watch(self, seq, ranges, every)


@pytest.fixture(params=[False, True], ids=["press", "watch"])
def both_paths(request, monkeypatch):
    """The test on a client that only presses, and on one with `watch`, the path real play takes."""
    if request.param:
        monkeypatch.setattr(FakeBattle, "watch", _watch, raising=False)


@pytest.fixture
def watching(monkeypatch):
    monkeypatch.setattr(FakeBattle, "watch", _watch, raising=False)


# -- node builders ------------------------------------------------------------------------------
def act(on_a, *, text="What will\nHOTWINGS do?", cursor_valid=(0, 1, 2, 3), **kw):
    return {"ctrl": "act", "text": text, "cursor": {"name": "act", "kind": "grid", "valid": list(cursor_valid)},
            "on": {"A": on_a, **kw.pop("on", {})}, **kw}


def move_menu(on_a, nmoves=2, **kw):
    return {"ctrl": "move", "text": "", "cursor": {"name": "move", "kind": "grid", "valid": list(range(nmoves))},
            "on": {"A": on_a, "B": "act", **kw.pop("on", {})}, **kw}


def text(msg, nxt, **kw):
    return {"text": msg, "on": {"A": nxt}, **kw}
