"""`--only battle_doubles` against the scripted four-battler fake (never the emulator)."""

import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.seats import MOVE_TARGET as T
from pipeline.rom import doctor
from pipeline.rom.discover.core import Found
from pipeline.rom.discover.doubles import find_target_cursor, step_battle_doubles
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.helpers.fake_battle import (
    ACURS, PSEL, SHOW, SHOWF, TCUR, TGT, FakeBattle, FakeTables, bmon, make_profile,
)

TACKLE, GROWL, HAZE, PECK = 33, 45, 114, 64
TARGETS = {TACKLE: T["selected"], PECK: T["selected"], GROWL: T["both"], HAZE: T["all_battlers"]}
OPENS = {TACKLE: "tgt", PECK: "tgt", GROWL: "show", HAZE: "showf"}
A_FORBIDDEN = {"tgt", "show", "showf", "party", "confirmed"}


class Tables(FakeTables):
    def move(self, i):
        return NS(**vars(super().move(i)), target=TARGETS.get(i, 0))


class SnapFake(FakeBattle):
    """FakeBattle whose memory also answers whole-region snapshot reads (zeros where nothing is mapped)."""

    def read_many(self, ranges):
        self.reads += 1
        mem, out = self._mem(), []
        for a, n in ranges:
            buf = bytearray(n)
            for base, d in mem.items():
                lo, hi = max(a, base), min(a + n, base + len(d))
                if lo < hi:
                    buf[lo - a:hi - a] = d[lo - base:hi - base]
            out.append(bytes(buf))
        return out


def nodes(moves, **over):
    def on_move(f):
        return OPENS.get(moves[f.vals["move"]], "confirmed")
    n = {
        "act": {"ctrls": {0: "act"}, "cursor": {"name": "act", "kind": "grid", "valid": [0, 1, 2, 3]},
                "on": {"A": lambda f: {0: "move", 2: "party"}.get(f.vals["act"])}},
        "move": {"ctrls": {0: "move"}, "cursor": {"name": "move", "kind": "grid", "valid": list(range(len(moves)))},
                 "on": {"A": on_move, "B": "act"}},
        # 1.9.3 order 0, 2, 3, 1 over the reachable battlers; starts on the foe's left
        "tgt": {"ctrls": {0: "tgt"}, "set": {"tgt": 1}, "cursor": {"name": "tgt", "kind": "battler", "ring": [2, 3, 1]},
                "on": {"B": "move", "A": "confirmed"}},
        "show": {"ctrls": {0: "show"}, "on": {"B": "move", "A": "confirmed"}},
        "showf": {"ctrls": {0: "showf"}, "on": {"B": "move", "A": "confirmed"}},
        "party": {"cb2": "party", "ctrls": {0: "psel"}, "on": {"B": "act", "A": "confirmed"}},
        "confirmed": {"ctrls": {2: "act"}},
        "weird": {},
    }
    for k, v in over.items():
        n[k] = {**n.get(k, {}), **v}
    return n


COPY = TCUR + 0x100


class CopyFake(SnapFake):
    """A second byte that follows the picker's cursor."""

    def _mem(self):
        return {**super()._mem(), COPY: bytes([self.vals["tgt"]])}


def picker_rom(*named):
    """The picker controller at TGT: one `ldr r0, =<address>` per name, then bx lr."""
    rom, at = bytearray(0x60000), (TGT & ~1) - ROM_BASE
    for i, a in enumerate(named):
        struct.pack_into("<H", rom, at + 2 * i, 0x4800 | (0x20 + 4 * i - (2 * i + 4 & ~3)) // 4)
        struct.pack_into("<I", rom, at + 0x20 + 4 * i, a)
    struct.pack_into("<HH", rom, at + 2 * len(named), 0x4770, 0xB500)
    return RomImage.from_bytes(bytes(rom))


def run(moves=(TACKLE, GROWL, HAZE), *, start="act", double=True, fake=SnapFake, tables=None, **over):
    p = make_profile(known=("over", "battle", "party"))
    out = Found(symbols=dict(p.symbols), mode_signatures=dict(p.mode_signatures), layouts=dict(p.layouts),
                battle_signatures=dict(p.battle_signatures))
    f = fake(nodes(list(moves), **over), start, trainer=True, double=double,
                 player=bmon(moves=tuple(moves) + (0,) * (4 - len(moves)), pp=(10,) * len(moves) + (0,) * (4 - len(moves))),
                 ally=bmon(personality=0x22), foe2=bmon(263, name="Foe2", personality=0x33))
    asked = []
    ok = step_battle_doubles(f, lambda q: asked.append(q) or "", out, tables or Tables())
    assert asked
    return ok, out, f


def test_records_picker_signature_and_cursor():
    ok, out, f = run()
    assert ok, out.pending
    assert out.battle_signatures["target_picker"] == TGT
    assert out.symbols["gMultiUsePlayerCursor"].addr == TCUR
    assert out.battle_signatures["show_targets"] == SHOW and out.battle_signatures["show_field"] == SHOWF
    assert out.symbols["gActionSelectionCursor"].size == 4 and out.symbols["gMoveSelectionCursor"].size == 4
    assert out.symbols["gActionSelectionCursor"].addr == ACURS
    assert any("u8[MAX_BATTLERS_COUNT]" in e for e in out.symbols["gMoveSelectionCursor"].evidence)
    assert ("tgt", "Right") in f.presses and f.unexpected == []


def test_records_party_select_and_returns():
    ok, out, f = run()
    assert out.battle_signatures["party_select"] == PSEL
    assert f.cur == "act" and f.presses[-1] == ("party", "B")


def test_no_spread_move_leaves_show_pending():
    ok, out, f = run(moves=(TACKLE, PECK))
    assert not ok
    assert "knows no such move" in out.pending["battle_signatures.show_targets"]
    assert "knows no such move" in out.pending["battle_signatures.show_field"]
    assert out.battle_signatures["target_picker"] == TGT and out.battle_signatures["party_select"] == PSEL
    assert "show_targets" not in out.battle_signatures


def test_preconditions_block_without_press():
    ok, out, f = run(double=False)
    assert not ok and f.presses == [] and "not a double battle" in out.pending["battle_signatures.target_picker"]
    ok, out, f = run(start="right", right={"ctrls": {2: "act"}})
    assert not ok and f.presses == [] and "action menu" in out.pending["battle_signatures.party_select"]
    assert out.symbols["gActionSelectionCursor"].size == 1


def test_never_a_in_picker_or_party():
    for moves in ((TACKLE, GROWL, HAZE), (HAZE, GROWL, TACKLE)):
        ok, out, f = run(moves=moves)
        assert ok, out.pending
        assert [p for p in f.presses if p[0] in A_FORBIDDEN and p[1] == "A"] == []
        assert {n for n, k in f.presses if k == "A"} <= {"act", "move"}
        assert "confirmed" not in f.visited


def test_b_not_read_back_stops():
    ok, out, f = run(tgt={"on": {"B": "weird", "A": "confirmed"}})
    assert not ok
    assert f.presses[-1] == ("tgt", "B") and f.cur == "weird"
    assert "move_menu" in out.pending["battle_signatures.target_picker"]
    assert "not reached" in out.pending["battle_signatures.party_select"]
    assert out.symbols["gActionSelectionCursor"].size == 1


def test_find_target_cursor():
    snaps = [{0x100: bytes([9, 1, 1])}, {0x100: bytes([9, 2, 3])}, {0x100: bytes([9, 3, 2])}]
    assert find_target_cursor(snaps, [1, 2, 3]) == [0x101]
    assert find_target_cursor(snaps, [1, 3, 2]) == [0x102]


@pytest.mark.parametrize("named, kept", [((TCUR,), TCUR), ((COPY,), COPY), ((TCUR, COPY), None), ((), None)])
def test_a_cursor_tie_is_settled_only_by_the_one_address_the_pickers_code_names(named, kept):
    t = Tables()
    t.rom = picker_rom(*named)
    ok, out, _ = run(fake=CopyFake, tables=t)
    if kept:
        assert ok and out.symbols["gMultiUsePlayerCursor"].addr == kept
        assert "its code names" in out.symbols["gMultiUsePlayerCursor"].evidence[0]
    else:
        assert not ok and "gMultiUsePlayerCursor" not in out.symbols
        assert "2 candidate(s)" in out.pending["gMultiUsePlayerCursor"]


def test_a_single_cursor_candidate_is_kept_without_reading_the_rom():
    t = Tables()
    t.rom = None                                   # any read raises
    ok, out, _ = run(tables=t)
    assert ok and out.symbols["gMultiUsePlayerCursor"].addr == TCUR


def test_doctor_names_new_needs():
    opt = doctor.TOOL_NEEDS["battle_turn"][1]
    for k in ("symbol:gMultiUsePlayerCursor", "battle_sig:target_picker", "battle_sig:party_select"):
        assert k in opt
        step, when = doctor.PRODUCERS[k]
        assert step == "battle_doubles" and "never confirms" in when
