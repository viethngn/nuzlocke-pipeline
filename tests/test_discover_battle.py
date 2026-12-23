"""Battle RAM discovery: finders on synthetic snapshots and steps against simulated clients."""

import struct

import pytest

from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import (
    EWRAM, IWRAM, Found, find_ball_slots, find_battle_mons, find_battle_text,
    choose_controller, find_battle_type_flags, find_controller_signature, find_cursor_byte, merge_profile,
    step_bag, step_battle_ram, step_trainer,
)
from pipeline.rom.profile import Profile, Symbol, from_dict, to_dict
from pipeline.state.pokemon import decode_party_mon
from tests.helpers.mon_builder import build_party_mon

from pipeline.rom.discover.battle import _run_value  # noqa: E402

EW, IW = EWRAM[0], IWRAM[0]

# Two BattlePokemon layouts that differ from the 1.9.3 header on purpose.
HEADER_LIKE = dict(
    species=0x00, attack=0x02, defense=0x04, speed=0x06, spAttack=0x08, spDefense=0x0A,
    moves=0x0C, ivs=0x14, statStages=0x18, ability=0x20, types=0x22, pp=0x25, hp=0x2A,
    level=0x2C, maxHP=0x2E, item=0x30, nickname=0x32, personality=0x50, status1=0x54,
    status2=0x58, otId=0x5C,
)
HEADER_LIKE_SIZE = 0x60
SHIFTED = dict(
    species=0x00, attack=0x02, defense=0x04, speed=0x06, spAttack=0x08, spDefense=0x0A,
    moves=0x0C, ivs=0x14, statStages=0x18, ability=0x24, types=0x26, pp=0x29, hp=0x30,
    level=0x32, maxHP=0x34, item=0x36, nickname=0x38, personality=0x48, status1=0x4C,
    status2=0x50, otId=0x54,
)
SHIFTED_SIZE = 0x68
SCATTERED = dict(SHIFTED, attack=0x04, defense=0x02)   # stats not in header order

TORCHIC, MUDKIP = 255, 258
TYPES = {TORCHIC: (11, 11), MUDKIP: (12, 12)}
ABILITIES = {TORCHIC: (66, 0, 0), MUDKIP: (67, 0, 0)}


def mon(species=TORCHIC, **kw):
    kw.setdefault("nickname", "TORCHIC" if species == TORCHIC else "MUDKIP")
    kw.setdefault("moves", (10, 45, 0, 0))
    kw.setdefault("pp", (35, 40, 0, 0))
    raw = build_party_mon(layout="expansion", species=species, **kw)
    return raw, decode_party_mon(raw, "expansion")


def bmon(L, size, m, *, ability, types=(11, 11, 0)):
    b = bytearray(size)
    put = lambda f, fmt, *v: struct.pack_into(fmt, b, L[f], *v)
    put("species", "<H", m.species)
    for f, k in zip(("attack", "defense", "speed", "spAttack", "spDefense"),
                    ("atk", "def", "spe", "spa", "spd")):
        put(f, "<H", m.stats[k])
    put("moves", "<4H", *m.moves)
    iv = sum(v << (5 * i) for i, v in enumerate(m.ivs.values()))
    put("ivs", "<I", iv)
    b[L["statStages"]:L["statStages"] + 8] = bytes([6] * 8)
    put("ability", "<H", ability)
    b[L["types"]:L["types"] + 3] = bytes(types)
    b[L["pp"]:L["pp"] + 4] = bytes(m.pp)
    put("hp", "<H", m.hp)
    put("level", "<B", m.level)
    put("maxHP", "<H", m.max_hp)
    put("item", "<H", m.held_item)
    name = encode_text(m.nickname)
    b[L["nickname"]:L["nickname"] + len(name)] = name
    put("personality", "<I", m.personality)
    put("status1", "<I", m.status)
    put("otId", "<I", m.ot_id)
    return bytes(b)


def world(L, size, lead, enemy, at=0x02023000):
    ew = bytearray(0x40000)
    off = at - EW
    ew[off:off + size] = bmon(L, size, lead, ability=66)
    ew[off + size:off + 2 * size] = bmon(L, size, enemy, ability=67, types=(12, 12, 0))
    return ew


def lead_enemy(**kw):
    _, lead = mon(TORCHIC, hp=19, max_hp=20, level=5, stats=(12, 10, 11, 14, 13), **kw)
    _, enemy = mon(MUDKIP, hp=21, max_hp=21, level=3, stats=(9, 8, 7, 6, 5),
                   personality=0x0BADF00D, ot_id=0x00070008, moves=(33, 45, 0, 0),
                   pp=(35, 40, 0, 0), ivs=(1, 2, 3, 4, 5, 6))
    return lead, enemy


def find(L, size, lead, enemy, **kw):
    ew = world(L, size, lead, enemy)
    return find_battle_mons(
        {EW: bytes(ew), IW: bytes(0x8000)}, lead, TYPES[lead.species],
        ABILITIES[lead.species], enemy=enemy, **kw)


# -- find_battle_mons ----------------------------------------------------------------------
def test_find_battle_mons():
    lead, enemy = lead_enemy()
    (m,) = find(HEADER_LIKE, HEADER_LIKE_SIZE, lead, enemy)
    assert m.addr == 0x02023000 and m.stride == HEADER_LIKE_SIZE
    assert m.offsets == {**HEADER_LIKE, "stats": HEADER_LIKE["attack"]}
    assert not m.missing
    assert "found by value" in m.evidence["species"]
    assert "found by value" in m.evidence["ivs"]
    for f in ("item", "status1", "status2"):
        assert "inferred (zero at discovery)" in m.evidence[f], f
    assert "found by value" in m.evidence["types"] and "0x00" in m.evidence["types"]


@pytest.mark.parametrize("L,size", [(SHIFTED, SHIFTED_SIZE), (SCATTERED, SHIFTED_SIZE)])
def test_find_battle_mons_discovers_a_layout_that_differs_from_the_header(L, size):
    lead, enemy = lead_enemy()
    (m,) = find(L, size, lead, enemy)
    assert m.stride == size
    for f, off in L.items():
        assert m.offsets[f] == off, f
    assert m.offsets["hp"] != HEADER_LIKE["hp"]


def test_find_battle_mons_full_hp_uses_header_order_and_says_so():
    lead, enemy = lead_enemy()
    _, lead = mon(TORCHIC, hp=20, max_hp=20, level=5, stats=(12, 10, 11, 14, 13))
    (m,) = find(SHIFTED, SHIFTED_SIZE, lead, enemy)
    assert (m.offsets["hp"], m.offsets["maxHP"]) == (SHIFTED["hp"], SHIFTED["maxHP"])
    assert "header order" in m.evidence["hp"]


def test_find_battle_mons_requires_the_enemy_at_the_stride():
    lead, enemy = lead_enemy()
    ew = world(SHIFTED, SHIFTED_SIZE, lead, enemy)
    ew[0x23000 + SHIFTED_SIZE:0x23000 + SHIFTED_SIZE + 2] = b"\x00\x00"   # wipe entry 1 species
    got = find_battle_mons({EW: bytes(ew), IW: bytes(0x8000)}, lead, (11, 11), (66, 0, 0),
                           enemy=enemy)
    assert got == []


def test_find_battle_mons_ignores_a_lone_species_hit():
    lead, enemy = lead_enemy()
    ew = bytearray(0x40000)
    struct.pack_into("<H", ew, 0x100, TORCHIC)
    assert find_battle_mons({EW: bytes(ew)}, lead, (11, 11), (66, 0, 0), enemy=enemy) == []


# -- cursor / signature / text -----------------------------------------------------------
def _snap(**vals):
    ew = bytearray(0x100)
    for off, v in vals.items():
        ew[int(off[1:], 16)] = v
    return {EW: bytes(ew)}


def test_find_cursor_byte():
    s0 = _snap(o10=0, o20=0, o30=5, o40=0)
    s1 = _snap(o10=1, o20=1, o30=6, o40=2)
    s2 = _snap(o10=0, o20=1, o30=5, o40=0)
    assert find_cursor_byte(s0, s1, s2, delta=1, start=0) == [EW + 0x10]
    assert find_cursor_byte(s0, s1, s2, delta=2, start=0) == [EW + 0x40]
    assert find_cursor_byte(s0, s1, s2, delta=1) == [EW + 0x10, EW + 0x30]


def _iw(entries: dict[int, int]) -> dict:
    iw = bytearray(0x100)
    for off, v in entries.items():
        struct.pack_into("<I", iw, off, v)
    return {IW: bytes(iw)}


def test_find_controller_signature():
    X, Y, Z = 0x080A1001, 0x080A2001, 0x080A3001
    act = [_iw({0: X, 4: Z, 16: 0x080B0001, 32: 0x080C0001, 48: 0x1234}) for _ in range(3)]
    act[1] = _iw({0: X, 4: Z, 16: 0x080B0002, 32: 0x080C0001, 48: 0x1234})   # 16 is not constant
    mv = [_iw({0: Y, 4: Z, 16: 0x080B0001, 32: 0x080C0001, 48: 0x1234}) for _ in range(3)]
    # 32 is constant across both menus and 16 drifts in the action menu: neither qualifies
    got = find_controller_signature(act, mv)
    assert got == [(IW, X, Y)]


def test_find_controller_signature_rejects_a_value_that_drifts():
    X, Y, Z = 0x080A1001, 0x080A2001, 0x080A3001
    act = [_iw({0: X, 4: Z}), _iw({0: X + 2, 4: Z})]
    mv = [_iw({0: Y, 4: Z}), _iw({0: Y, 4: Z})]
    assert find_controller_signature(act, mv) == []


def test_find_battle_text():
    ew = bytearray(0x1000)
    text = encode_text("Wild TORCHIC appeared!")
    ew[0x200:0x200 + len(text)] = text
    ew[0x600:0x600 + 8] = encode_text("appeared")[:-1]       # a bare fragment elsewhere
    hits = find_battle_text(bytes(ew), "appeared")
    assert EW + 0x200 + len("Wild TORCHIC ") in hits and EW + 0x600 in hits
    assert find_battle_text(bytes(0x100), "appeared") == []


# -- profile fields and merge ------------------------------------------------------------
def test_merge_profile_carries_fields_discovery_does_not_produce():
    old = Profile(
        "r", "s", "b", "expansion", symbols={"gMain": Symbol(1, 4, ["x"])},
        rom_tables={"species": {"addr": "0x1"}}, layouts={"BattlePokemon": {"species": 0}, "A": {"k": 1}},
        battle_signatures={"action_menu": 1}, mechanics={"gen": 9},
    )
    new = Profile("r", "s", "b", "expansion", layouts={"BattlePokemon": {"species": 4}},
                  battle_signatures={"move_menu": 2})
    m = merge_profile(old, new)
    assert m.rom_tables == {"species": {"addr": "0x1"}}
    assert m.layouts == {"BattlePokemon": {"species": 4}, "A": {"k": 1}}   # new wins per key
    assert m.battle_signatures == {"action_menu": 1, "move_menu": 2}
    assert m.mechanics == {"gen": 9}


def test_profile_new_fields_round_trip_and_old_profiles_load():
    p = Profile("r", "s", "b", "expansion", layouts={"BattlePokemon": {"hp": 4}},
                battle_signatures={"action_menu": 5}, mechanics={"gen": 9})
    assert from_dict(to_dict(p)) == p
    d = to_dict(p)
    for k in ("layouts", "battle_signatures", "mechanics"):
        del d[k]
    q = from_dict(d)
    assert q.layouts == {} and q.battle_signatures == {} and q.mechanics == {}


def test_discover_split_reexports():
    import pipeline.rom.discover as pkg
    from pipeline.rom.discover import core, dialogue, m1, map as map_mod, battle
    for name in ("snapshot", "diff_candidates", "find_party", "Found", "merge_profile",
                 "render_report", "step_battle", "step_dialogue", "step_map", "step_objects",
                 "run_discovery", "discover", "ALL_STEPS", "step_battle_ram", "step_bag",
                 "step_trainer"):
        assert hasattr(pkg, name), name
    assert pkg.step_battle is m1.step_battle and pkg.step_map is map_mod.step_map
    assert pkg.step_dialogue is dialogue.step_dialogue and pkg.Found is core.Found
    assert pkg.step_battle_ram is battle.step_battle_ram
    # the three new steps run only through --only
    assert not {"battle_ram", "battle_bag", "trainer"} & set(pkg.ALL_STEPS)
    assert {"bag", "storage"} <= set(pkg.ALL_STEPS)
    assert "battle" in pkg.ALL_STEPS


# -- simulated battle -------------------------------------------------------------------
PARTY, ENEMY = 0x02024000, 0x02024400
BMONS = 0x02023000
TEXTBUF = 0x02022000
ACT_CUR, MOVE_CUR = 0x02022100, 0x02022110
CTRL = 0x03005D70
X_ACT, Y_MOVE, Z_OPP = 0x0806A001, 0x0806B001, 0x0806C001
Z_RUN = 0x0806D001
GMAIN, CB_OVER, CB_BATTLE, CB_STALE = 0x03001000, 0x08001001, 0x08002001, 0x08003001


class BattleSim:
    """Action menu is a 2x2 grid (FIGHT BAG / POKEMON RUN); A on FIGHT opens the move menu."""

    def __init__(self, n_moves=2, with_text=True):
        moves = ((10, 45, 33, 39)[:n_moves] + (0, 0, 0, 0))[:4]
        pp = ((35, 40, 35, 30)[:n_moves] + (0, 0, 0, 0))[:4]
        lead_kw = dict(hp=19, max_hp=20, level=5, stats=(12, 10, 11, 14, 13), moves=moves, pp=pp)
        raw_l, self.lead = mon(TORCHIC, **lead_kw)
        raw_e, self.enemy = mon(MUDKIP, hp=21, max_hp=21, level=3, stats=(9, 8, 7, 6, 5),
                                personality=0x0BADF00D, ot_id=0x00070008, moves=(33, 45, 0, 0),
                                pp=(35, 40, 0, 0), ivs=(1, 2, 3, 4, 5, 6))
        self.ew = world(SHIFTED, SHIFTED_SIZE, self.lead, self.enemy, BMONS)
        self.ew[PARTY - EW:PARTY - EW + 100] = raw_l
        self.ew[ENEMY - EW:ENEMY - EW + 100] = raw_e
        if with_text:
            t = encode_text("Wild MUDKIP appeared!")
            self.ew[TEXTBUF - EW:TEXTBUF - EW + len(t)] = t
        self.iw = bytearray(0x8000)
        self.n_moves = n_moves
        self.phase, self.act, self.mv = "action", 0, 0
        self.after_run_a = 0          # A presses once RUN was chosen
        self.since_final_a = None     # frames since the A that ends "Got away safely!"
        self.presses: list[tuple[str, str, int]] = []
        self.ran = False
        self.run_text = "Got away safely!"   # written to the battle text on RUN
        self._sync()

    def _sync(self):
        self.ew[ACT_CUR - EW] = self.act
        self.ew[MOVE_CUR - EW] = self.mv
        if self.since_final_a is None:
            cb2 = CB_BATTLE
        else:   # fade, then a stale dialogue frame, then the overworld
            cb2 = CB_STALE if self.since_final_a < 100 else CB_OVER
        if self.since_final_a is not None and 20 < self.since_final_a < 30:
            cb2 = CB_STALE
        struct.pack_into("<I", self.iw, GMAIN - IW + 4, cb2)
        v = Z_RUN if self.ran else X_ACT if self.phase == "action" else Y_MOVE
        struct.pack_into("<II", self.iw, CTRL - IW, v, Z_OPP)

    def advance(self, n):
        if self.since_final_a is not None:
            self.since_final_a += n
            self._sync()
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        self.presses.append((k, self.phase, self.act if self.phase == "action" else self.mv))
        if self.ran and k == "A":
            self.after_run_a += 1
            if self.after_run_a == 2:          # text 1 "Got away safely!" -> second A ends it
                self.since_final_a = 0
        if self.phase == "action":
            if k == "Right" and self.act % 2 == 0:
                self.act += 1
            elif k == "Left" and self.act % 2 == 1:
                self.act -= 1
            elif k == "Down" and self.act < 2:
                self.act += 2
            elif k == "Up" and self.act >= 2:
                self.act -= 2
            elif k == "A" and self.act == 0:
                self.phase = "move"
            elif k == "A" and self.act == 3:
                self.ran = True
                t = encode_text(self.run_text)
                self.ew[TEXTBUF - EW:TEXTBUF - EW + 0x100] = bytes(0x100)
                self.ew[TEXTBUF - EW:TEXTBUF - EW + len(t)] = t
        else:
            if k == "Right" and self.mv % 2 == 0 and self.mv + 1 < self.n_moves:
                self.mv += 1
            elif k == "Left" and self.mv % 2 == 1:
                self.mv -= 1
            elif k == "Down" and self.mv < 2 and self.mv + 2 < self.n_moves:
                self.mv += 2
            elif k == "Up" and self.mv >= 2:
                self.mv -= 2
            elif k == "B":
                self.phase, self.mv = "action", 0
        self._sync()
        return 0

    def read(self, addr, n):
        return self.read_many([(addr, n)])[0]

    def read_many(self, rs):
        out = []
        for a, n in rs:
            mem, base = (self.ew, EW) if a < IW else (self.iw, IW)
            out.append(bytes(mem[a - base:a - base + n]))
        return out


class Tables:
    def species(self, i):
        class S:
            types = TYPES[i]
            abilities = ABILITIES[i]
        return S


def _out():
    out = Found()
    out.symbols["gPlayerParty"] = Symbol(PARTY, 600, ["t"])
    out.symbols["gEnemyParty"] = Symbol(ENEMY, 600, ["t"])
    out.symbols["gMain"] = Symbol(GMAIN, 1084, ["t"])
    out.mode_signatures = {"overworld": CB_OVER, "battle": CB_BATTLE}
    return out


PROMPT = "Walk into tall grass until a wild battle starts and the FIGHT menu shows, then press Enter"


def test_step_battle_ram_end_to_end():
    c = BattleSim()
    out, asked = _out(), []
    assert step_battle_ram(c, lambda q: asked.append(q) or "", "expansion", Tables(), out), out.pending
    assert asked == [PROMPT]
    s = out.symbols
    assert s["gBattleMons"].addr == BMONS and s["gBattleMons"].size == 4 * SHIFTED_SIZE
    assert s["gActionSelectionCursor"].addr == ACT_CUR
    assert s["gMoveSelectionCursor"].addr == MOVE_CUR
    assert s["gBattlerControllerFuncs"].addr == CTRL
    assert s["gDisplayedStringBattle"].addr == TEXTBUF
    assert all(sym.evidence for sym in s.values() if sym.addr in (BMONS, ACT_CUR, MOVE_CUR, CTRL))
    assert out.layouts["BattlePokemon"]["hp"] == SHIFTED["hp"]
    assert out.layouts["BattlePokemon"]["status1"] == SHIFTED["status1"]
    assert out.layouts["BattlePokemon.stride"] == SHIFTED_SIZE
    assert "inferred (zero at discovery)" in out.layouts["BattlePokemon.evidence"]["status1"]
    assert out.battle_signatures == {"action_menu": X_ACT, "move_menu": Y_MOVE}
    # it never selects a move, never opens the bag, and ends with RUN
    assert not [p for p in c.presses if p[0] == "A" and p[1] == "move"]
    # FIGHT, RUN, then two A presses on the "Got away safely!" text (never earlier)
    assert [p for p in c.presses if p[0] == "A"] == [("A", "action", 0)] + [("A", "action", 3)] * 3
    assert c.ran and c.after_run_a == 2 and "run" not in out.pending


def test_step_battle_ram_does_not_stop_on_the_stale_dialogue_frame_and_reports_failure():
    c = BattleSim()
    c.after_run_a = -100                     # the text never ends: overworld never arrives
    out = _out()
    assert not step_battle_ram(c, lambda q: "", "expansion", Tables(), out)
    assert "not stable" in out.pending["run"]
    assert c.presses.count(("A", "action", 3)) == 1 + 5      # RUN + at most 5 text presses


def test_step_battle_ram_run_needs_gmain_to_confirm_exit():
    c = BattleSim()
    out = _out()
    del out.symbols["gMain"]
    assert not step_battle_ram(c, lambda q: "", "expansion", Tables(), out)
    assert "gMain" in out.pending["run"]


def test_step_battle_ram_uses_down_for_three_or_more_moves():
    c = BattleSim(n_moves=4)
    out = _out()
    assert step_battle_ram(c, lambda q: "", "expansion", Tables(), out), out.pending
    assert out.symbols["gMoveSelectionCursor"].addr == MOVE_CUR
    assert ("Down", "move", 0) in c.presses and ("Up", "move", 2) in c.presses
    assert any("+2" in e for e in out.symbols["gMoveSelectionCursor"].evidence)


def test_step_battle_ram_never_presses_a_when_the_cursor_is_unverified():
    c = BattleSim()
    c.ew[ACT_CUR - EW] = 0
    orig = c._sync
    c._sync = lambda: (orig(), c.ew.__setitem__(ACT_CUR - EW, 0))   # cursor byte never moves
    out = _out()
    ok = step_battle_ram(c, lambda q: "", "expansion", Tables(), out)
    assert not ok
    assert "gActionSelectionCursor" in out.pending
    assert not [p for p in c.presses if p[0] == "A"]


def test_step_battle_ram_finds_the_what_will_prompt_first():
    c = BattleSim(with_text=False)
    t = encode_text("What will TORCHIC do?")
    c.ew[TEXTBUF - EW:TEXTBUF - EW + len(t)] = t
    stale = encode_text("Wild MUDKIP appeared!")          # old copy elsewhere must not matter
    c.ew[TEXTBUF - EW + 0x400:TEXTBUF - EW + 0x400 + len(stale)] = stale
    out = _out()
    assert step_battle_ram(c, lambda q: "", "expansion", Tables(), out), out.pending
    assert out.symbols["gDisplayedStringBattle"].addr == TEXTBUF
    assert any("What will" in e for e in out.symbols["gDisplayedStringBattle"].evidence)
    assert any("RUN text" in e for e in out.symbols["gBattlerControllerFuncs"].evidence)


def test_controller_run_phase_drops_a_candidate_that_moves_during_run_text():
    X, Y, Z = 0x080A1001, 0x080A2001, 0x080A3001
    mk = lambda a, b: _iw({0: a, 4: Z, 16: b, 20: Z})
    act = [mk(X, X), mk(X, X)]
    mv = [mk(Y, Y), mk(Y, Y)]
    assert len(find_controller_signature(act, mv)) == 2
    run = [mk(0x080A4001, 0x080A5001), mk(0x080A4001, 0x080A5002), mk(0x080A4001, 0x080A5003)]
    assert find_controller_signature(act, mv, run) == [(IW, X, Y)]
    assert _run_value(run, IW) == 0x080A4001 and _run_value(run, IW + 16) is None
    # Z may equal X or Y without hard-failing; and a filter that would empty the list is ignored
    same = [mk(X, X)] * 3
    assert len(find_controller_signature(act, mv, same)) == 2
    drift = [mk(0x080A4001, 0x080A5001), mk(0x080A4002, 0x080A5002)]
    assert len(find_controller_signature(act, mv, drift)) == 2


def test_controller_must_read_x_again_after_leaving_the_move_menu():
    X, Y, Z = 0x080A1001, 0x080A2001, 0x080A3001
    mk = lambda a, b: _iw({0: a, 4: Z, 16: b, 20: Z})
    act = [mk(X, X), mk(X, X)]
    mv = [mk(Y, Y), mk(Y, Y)]
    back_in_action = mk(X, Y)           # slot 16 stays in the move-menu value after B
    assert len(find_controller_signature(act, mv)) == 2
    assert find_controller_signature(act + [back_in_action], mv) == [(IW, X, Y)]


def test_choose_controller_uses_the_prior_else_stays_ambiguous():
    cands = [(0x03000138, 1, 2), (0x03006848, 1, 2), (0x03007000, 1, 2)]
    assert choose_controller(cands[:1], None) == cands[0]
    assert choose_controller(cands, None) is None
    assert choose_controller(cands, 0x03006840) == cands[1]
    assert choose_controller(cands, 0x03004000) is None      # nothing near the prior


def test_step_battle_ram_lists_every_controller_candidate_when_ambiguous():
    c = BattleSim()
    orig = c._sync

    def twin():                                  # a second slot that tracks entry 0 exactly
        orig()
        c.iw[0x200:0x208] = c.iw[CTRL - IW:CTRL - IW + 8]
    c._sync = twin
    twin()
    out = _out()
    assert not step_battle_ram(c, lambda q: "", "expansion", Tables(), out)
    msg = out.pending["gBattlerControllerFuncs"]
    assert "2 candidate" in msg and f"0x{IW + 0x200:08X}" in msg and f"X=0x{X_ACT:08X}" in msg
    assert f"Z=0x{Z_RUN:08X}" in msg


def test_step_battle_ram_text_missing_is_pending_not_fatal():
    c = BattleSim(with_text=False)
    out = _out()
    step_battle_ram(c, lambda q: "", "expansion", Tables(), out)
    assert "gDisplayedStringBattle" in out.pending
    assert out.symbols["gBattleMons"].addr == BMONS


# -- bag --------------------------------------------------------------------------------
SB1, SB2 = 0x02025000, 0x02026000
BAG_POCKET = 0x02027000
BAG_CURSOR = BAG_POCKET + 5          # cursorPosition[1] == pocket + 3 + 2 * 1
DECOYS_P, DECOYS_C = (0x02027100, 0x02027300), (0x02027040, 0x02027200)
KEY = 0xBEEF1234
BALL_ID, BALLS_OFF, BALLS = 4, 0x430, 7
BAG_GMAIN, BAG_CB2, BATTLE_CB2 = IW + 0x200, 0x08123457, 0x08000111
BALLS_POCKET = 1


class BagSim:
    def __init__(self, decoys=False):
        self.decoys = decoys
        self.ew = bytearray(0x40000)
        self.iw = bytearray(0x8000)
        struct.pack_into("<II", self.iw, 0x5D8C, SB1, SB2)
        struct.pack_into("<I", self.ew, SB2 - EW + 0xAC, KEY)
        struct.pack_into("<HH", self.ew, SB1 - EW + BALLS_OFF, BALL_ID, BALLS ^ (KEY & 0xFFFF))
        struct.pack_into("<HH", self.ew, SB1 - EW + BALLS_OFF + 4, 3, 5 ^ (KEY & 0xFFFF))
        self.phase, self.act, self.pocket, self.cur = "action", 0, BALLS_POCKET, 0
        self.presses = []
        self._sync()

    def _sync(self):
        self.ew[ACT_CUR - EW] = self.act
        self.ew[BAG_POCKET - EW] = self.pocket
        self.ew[BAG_CURSOR - EW] = self.cur
        if self.decoys:
            for a in DECOYS_P:
                self.ew[a - EW] = self.pocket
            for a in DECOYS_C:
                self.ew[a - EW] = self.cur
        struct.pack_into("<I", self.iw, BAG_GMAIN - IW + 4, BAG_CB2 if self.phase == "bag" else BATTLE_CB2)

    def advance(self, n):
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        self.presses.append((k, self.phase))
        if self.phase == "action":
            if k == "Right" and self.act == 0:
                self.act = 1
            elif k == "Left" and self.act == 1:
                self.act = 0
            elif k == "A" and self.act == 1:
                self.phase = "bag"
        else:
            if k == "Right" and self.pocket < 3:
                self.pocket += 1
            elif k == "Left" and self.pocket > 0:
                self.pocket -= 1
            elif k == "Down" and self.cur < 4:
                self.cur += 1
            elif k == "Up" and self.cur > 0:
                self.cur -= 1
            elif k == "B":
                self.phase = "action"
        self._sync()
        return 0

    read = BattleSim.read
    read_many = BattleSim.read_many


class ItemTables:
    def item_id(self, name):
        return BALL_ID if name == "POKé BALL" else None


def test_find_ball_slots():
    sb1 = bytearray(0x800)
    struct.pack_into("<HH", sb1, 0x430, BALL_ID, BALLS ^ 0x1234)
    struct.pack_into("<HH", sb1, 0x434, 3, 5 ^ 0x1234)
    sb2 = bytearray(0x100)
    struct.pack_into("<I", sb2, 0xAC, 0xAAAA1234)
    got = find_ball_slots(bytes(sb1), bytes(sb2), BALL_ID, BALLS)
    assert got == [(0x430, 0xAC, 0x1234)]
    assert find_ball_slots(bytes(sb1), bytes(sb2), BALL_ID, BALLS + 1) == []


def test_step_bag():
    c = BagSim()
    out = Found()
    out.symbols["gSaveBlock1Ptr"] = Symbol(IW + 0x5D8C, 4, ["t"])
    out.symbols["gSaveBlock2Ptr"] = Symbol(IW + 0x5D90, 4, ["t"])
    out.symbols["gActionSelectionCursor"] = Symbol(ACT_CUR, 1, ["t"])
    out.symbols["gMain"] = Symbol(BAG_GMAIN, 0x400, ["t"])
    asked = []

    def ask(q):
        asked.append(q)
        if "POKé BALLS pocket" in q:
            return "y"
        return str(BALLS) if "POKé BALLs" in q else ""

    assert step_bag(c, ask, ItemTables(), out), out.pending
    assert out.symbols["gBagPosition.pocket"].addr == BAG_POCKET
    assert out.symbols["gBagPosition.cursor"].addr == BAG_CURSOR
    assert out.symbols["sb1.bagPokeBalls"].addr == BALLS_OFF
    assert out.symbols["sb2.encryptionKey"].addr == 0xAC
    assert len(asked) == 3
    assert c.phase == "action" and c.act == 0                     # left the bag with B, cursor restored
    assert c.presses.count(("A", "action")) == 1


def test_step_bag_structural_pair_beats_cycling_decoys():
    c = BagSim(decoys=True)
    out = Found()
    out.symbols["gSaveBlock1Ptr"] = Symbol(IW + 0x5D8C, 4, ["t"])
    out.symbols["gSaveBlock2Ptr"] = Symbol(IW + 0x5D90, 4, ["t"])
    out.symbols["gActionSelectionCursor"] = Symbol(ACT_CUR, 1, ["t"])
    out.symbols["gMain"] = Symbol(BAG_GMAIN, 0x400, ["t"])
    ask = lambda q: "y" if "POKé BALLS pocket" in q else (str(BALLS) if "POKé BALLs" in q else "")
    assert step_bag(c, ask, ItemTables(), out), out.pending
    assert out.symbols["gBagPosition.pocket"].addr == BAG_POCKET
    assert out.symbols["gBagPosition.pocket"].size == 1
    assert out.symbols["gBagPosition.cursor"].addr == BAG_CURSOR
    assert out.symbols["gBagPosition"].addr == BAG_POCKET - 5
    assert "structural" in " ".join(out.symbols["gBagPosition.cursor"].evidence)
    assert c.cur == 0 and c.pocket == BALLS_POCKET


def test_step_bag_pending_without_a_structural_pair():
    c = BagSim(decoys=True)
    c.ew[BAG_CURSOR - EW] = 0
    out = Found()
    out.symbols["gSaveBlock1Ptr"] = Symbol(IW + 0x5D8C, 4, ["t"])
    out.symbols["gSaveBlock2Ptr"] = Symbol(IW + 0x5D90, 4, ["t"])
    out.symbols["gMain"] = Symbol(BAG_GMAIN, 0x400, ["t"])
    c._sync = lambda orig=c._sync: (orig(), c.ew.__setitem__(BAG_CURSOR - EW, 0))[0]  # real cursor never moves
    c.phase = "bag"
    ask = lambda q: "y" if "POKé BALLS pocket" in q else (str(BALLS) if "POKé BALLs" in q else "")
    assert not step_bag(c, ask, ItemTables(), out)
    assert "gBagPosition.cursor" in out.pending and "gBagPosition.pocket" in out.pending


def test_bag_step_records_signature_and_pocket():
    c = BagSim()
    out = Found()
    out.symbols["gSaveBlock1Ptr"] = Symbol(IW + 0x5D8C, 4, ["t"])
    out.symbols["gSaveBlock2Ptr"] = Symbol(IW + 0x5D90, 4, ["t"])
    out.symbols["gActionSelectionCursor"] = Symbol(ACT_CUR, 1, ["t"])
    out.symbols["gMain"] = Symbol(BAG_GMAIN, 0x400, ["t"])
    ask = lambda q: "y" if "pocket right now" in q else (str(BALLS) if "POKé BALLs" in q else "")
    assert step_bag(c, ask, ItemTables(), out), out.pending
    assert out.mode_signatures["bag"] == BAG_CB2
    assert out.layouts["Bag"]["balls_pocket"] == BALLS_POCKET
    # not confirmed on screen -> nothing recorded, stays pending
    c2, out2 = BagSim(), Found()
    out2.symbols.update({k: v for k, v in out.symbols.items() if k in ("gSaveBlock1Ptr", "gSaveBlock2Ptr",
                                                                    "gActionSelectionCursor", "gMain")})
    no = lambda q: "n" if "pocket right now" in q else (str(BALLS) if "POKé BALLs" in q else "")
    assert not step_bag(c2, no, ItemTables(), out2)
    assert "Bag" not in out2.layouts and "layouts.Bag.balls_pocket" in out2.pending


# -- trainer ----------------------------------------------------------------------------
def test_find_battle_type_flags():
    def snap(a, b, c):
        ew = bytearray(0x100)
        struct.pack_into("<III", ew, 0, a, b, c)
        return {EW: bytes(ew)}

    # wild 0x4 / trainer 0xC (bit 2 is set in every local battle); +4 changes without bit 3
    assert find_battle_type_flags(snap(4, 0, 0), snap(0xC, 1, 0)) == [EW]
    assert find_battle_type_flags(snap(0, 0, 0), snap(8, 1, 0)) == [EW]
    assert find_battle_type_flags(snap(0xC, 0, 0), snap(0xC, 1, 0)) == []     # bit 3 already set in wild
    assert find_battle_type_flags(snap(4, 0, 0), snap(0x1C, 1, 0)) == []     # differs by more than bit 3
    assert find_battle_type_flags(snap(0, 0, 0), snap(0x1000008, 0, 0)) == []


class TrainerSim:
    def __init__(self):
        self.ew = bytearray(0x40000)
        self.iw = bytearray(0x8000)

    def advance(self, n):
        return 0

    read = BattleSim.read
    read_many = BattleSim.read_many


def _put(c, a, v):
    buf, base = (c.iw, IW) if a >= IW else (c.ew, EW)
    struct.pack_into("<I", buf, a - base, v)


def _trainer_ask(c, addrs):
    def ask(q):
        if "wild battle and wait" in q:
            for a in addrs:
                _put(c, a, 4)
        elif "trainer battle" in q:
            for a in addrs:
                _put(c, a, 0xC)
        return ""
    return ask


def test_step_trainer():
    c = TrainerSim()
    out = Found()
    assert step_trainer(c, _trainer_ask(c, [EW + 0x40]), out), out.pending
    assert out.symbols["gBattleTypeFlags"].addr == EW + 0x40
    assert "bit 3" in " ".join(out.symbols["gBattleTypeFlags"].evidence)


def test_step_trainer_prefers_the_candidate_just_below_gbattlemons():
    near, far = EW + 0x2C0, EW + 0x1AC00
    c = TrainerSim()
    out = Found()
    out.symbols["gBattleMons"] = Symbol(EW + 0x360, 0x2000, ["t"])
    assert step_trainer(c, _trainer_ask(c, [far, near]), out), out.pending
    assert out.symbols["gBattleTypeFlags"].addr == near
    assert f"0x{far:08X}" in " ".join(out.symbols["gBattleTypeFlags"].evidence)
    # without gBattleMons the two candidates stay pending
    c2, out2 = TrainerSim(), Found()
    assert not step_trainer(c2, _trainer_ask(c2, [far, near]), out2)
    assert "gBattleTypeFlags" in out2.pending


def test_step_trainer_breaks_a_tie_with_pret_symbols():
    cands = [0x02022FEC, 0x02024B2C, 0x0203C7B8, 0x03001594]     # vanilla Emerald, live trainer battle
    c = TrainerSim()
    out = Found(sha1="f3ae088181bf583e55daf962a92bb46f4f1d07b7")
    assert step_trainer(c, _trainer_ask(c, cands), out), out.pending
    assert out.symbols["gBattleTypeFlags"].addr == 0x02022FEC
    assert "pret symbols" in " ".join(out.symbols["gBattleTypeFlags"].evidence)
    c2, out2 = TrainerSim(), Found(sha1="")
    assert not step_trainer(c2, _trainer_ask(c2, cands), out2)
    assert "gBattleTypeFlags" in out2.pending


def test_controller_signature_requires_odd_thumb_pointers_live_values():
    def snap(v1, v2, v3):
        iw = bytearray(0x8000)
        for off, v in ((0x2244, v1), (0x67E0, v2), (0x6830, v3)):
            struct.pack_into("<II", iw, off, v, 0x08B40000)
        return {IW: bytes(iw)}

    act = [snap(0x0805CD35, 0x08B481E4, 0x08B47B84)] * 3
    mv = [snap(0x0805D5CD, 0x08B47B84, 0x08B47BA8)] * 3
    run = [snap(0x080666D1, 0x08B47B84, 0x08B47B84)] * 3
    got = find_controller_signature(act, mv, run)
    assert got == [(IW + 0x2244, 0x0805CD35, 0x0805D5CD)]
    assert _run_value(run, IW + 0x2244) == 0x080666D1
    assert _run_value(run, IW + 0x67E0) is None          # even Z


def test_finish_run_presses_nothing_when_the_controller_is_unresolved():
    c = BattleSim()
    orig = c._sync

    def twin():                                  # ambiguous controller -> unresolved
        orig()
        c.iw[0x200:0x208] = c.iw[CTRL - IW:CTRL - IW + 8]
    c._sync = twin
    twin()
    out = _out()
    assert not step_battle_ram(c, lambda q: "", "expansion", Tables(), out)
    assert "gBattlerControllerFuncs" in out.pending
    assert "by hand" in out.pending["run"] and c.after_run_a == 0


def test_finish_run_never_answers_a_use_next_prompt():
    c = BattleSim()
    c.run_text = "Use next POKéMON?"              # escape failed, lead fainted, yes/no box up
    out = _out()
    assert not step_battle_ram(c, lambda q: "", "expansion", Tables(), out)
    assert c.after_run_a == 0
    assert "by hand" in out.pending["run"] and "Use next" in out.pending["run"]


def test_condition_priors_are_the_expansion_header_bits():
    """include/constants/battle.h at expansion/1.9.3: Fairy Lock is field bit 11, bit 31 of gStatuses3 is Sky Drop."""
    from pipeline.battle.condition_discovery import FIELD_PRIORS, SIDE_PRIORS, STATUS3_PRIORS
    assert FIELD_PRIORS["fairy_lock"] == 1 << 11 and FIELD_PRIORS["ion_deluge"] == 1 << 10
    assert STATUS3_PRIORS["laser_focus"] == 1 << 29 and 1 << 31 not in STATUS3_PRIORS.values()
    assert STATUS3_PRIORS["leech_seed"] == 1 << 2 and STATUS3_PRIORS["aqua_ring"] == 1 << 28
    assert SIDE_PRIORS["spikes"] == 1 << 4


@pytest.mark.parametrize("rom_id, size", [("t", 0x1C), ("pokemon-hns-79ee6df0", 0x20)])
def test_step_bag_position_size_follows_the_engines_pockets(rom_id, size):
    """1.15.2 has 5 pockets, Heart & Soul's patch of it 6 (Medicine)."""
    out, tables = Found(), ItemTables()
    tables.profile = Profile(rom_id=rom_id, sha1="", base="x", layout="expansion",
                             mechanics={"engine": "pokeemerald-expansion 1.15.2"})
    out.symbols["gSaveBlock1Ptr"] = Symbol(IW + 0x5D8C, 4, ["t"])
    out.symbols["gSaveBlock2Ptr"] = Symbol(IW + 0x5D90, 4, ["t"])
    out.symbols["gActionSelectionCursor"] = Symbol(ACT_CUR, 1, ["t"])
    out.symbols["gMain"] = Symbol(BAG_GMAIN, 0x400, ["t"])
    ask = lambda q: "y" if "POKé BALLS pocket" in q else (str(BALLS) if "POKé BALLs" in q else "")
    assert step_bag(BagSim(), ask, tables, out), out.pending
    assert out.symbols["gBagPosition"].size == size
