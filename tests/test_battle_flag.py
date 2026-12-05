"""D-262: battle_flag discovery (gMain.inBattle with a bit mask), Symbol.mask in the profile, read_state's battle
party screen, and learn_move routed to the battle actor on that screen."""
import argparse
import dataclasses
import struct
from types import SimpleNamespace as NS

import pytest

from pipeline import cli, mcp_server
from pipeline.exec.executor import Executor
from pipeline.rom.discover.battle_flag import flag_candidates, step_battle_flag
from pipeline.rom.discover.core import EXTRA_STEPS, PRESSING_STEPS, Found
from pipeline.rom.profile import Profile, Symbol, from_dict, to_dict
from pipeline.state.reader import BATTLE_FLAG, GameState, read_state
from tests.test_discover_gate import session  # noqa: F401  (fixture)
from tests.test_reader import Fake, make_profile

OVER, PARTY, BATTLE = 0x08001001, 0x08006001, 0x08002001
GM = 0x03000100
FLAG_OFF = 0x439           # where the fake gMain keeps its in-battle byte
SIGS = {"overworld": OVER, "party_menu": PARTY, "battle": BATTLE}


# -- flag_candidates -------------------------------------------------------------------------------------------------
def test_one_bit_set_only_in_battle_is_the_candidate():
    off, on = bytes([0x00, 0x01]), bytes([0x02, 0x01])   # byte 1 bit 0 is set everywhere: not a candidate
    assert flag_candidates([(off, False), (on, True)]) == [(0, 0x02)]


def test_bits_set_in_one_non_battle_snapshot_or_clear_in_one_battle_snapshot_drop_out():
    snaps = [(bytes([0x00]), False), (bytes([0x04]), False), (bytes([0x07]), True), (bytes([0x03]), True)]
    assert flag_candidates(snaps) == [(0, 0x01), (0, 0x02)]


def test_candidates_cover_only_the_shortest_snapshot():
    assert flag_candidates([(bytes([0, 0]), False), (bytes([1]), True)]) == [(0, 0x01)]


def test_bytes_of_a_word_that_holds_a_pointer_in_any_snapshot_drop_out():
    # word 0 is a callback in battle (0x08...), word 1 an IWRAM pointer only on the field; byte 8 is the real flag
    field, battle = bytearray(12), bytearray(12)
    field[4:8], battle[0:4] = (0x03000010).to_bytes(4, "little"), (0x08001001).to_bytes(4, "little")
    battle[8] = 0x02
    assert flag_candidates([(bytes(field), False), (bytes(battle), True)]) == [(8, 0x02)]


# -- step_battle_flag ------------------------------------------------------------------------------------------------
def gmain(cb2: int, flag: int, noise: int = 0) -> bytes:
    b = bytearray(0x500)
    struct.pack_into("<I", b, 4, cb2)
    b[FLAG_OFF] = flag
    b[0x10] = noise
    return bytes(b)


class Snapper:
    """Each ask moves the game to the next scripted gMain; reads serve it. Nothing else may be called."""

    def __init__(self, states, answers=None):
        self.states, self.answers, self.i, self.asked, self.reads = list(states), list(answers or []), -1, [], []

    def ask(self, q):
        self.asked.append(q)
        self.i += 1
        return self.answers[self.i] if self.i < len(self.answers) else ""

    def read(self, addr, n):
        self.reads.append((addr, n))
        assert addr == GM
        return self.states[self.i][:n]

    def __getattr__(self, name):
        raise AssertionError(f"client.{name} called")   # presses nothing


def found(size=0x500, sigs=SIGS):
    f = Found()
    f.symbols["gMain"] = Symbol(GM, size, ["t"])
    f.mode_signatures.update(sigs)
    return f


BASE4 = [gmain(OVER, 0x00), gmain(PARTY, 0x00), gmain(BATTLE, 0x02), gmain(PARTY, 0x02)]


def test_exactly_one_bit_is_written_as_gmain_inbattle_with_its_mask():
    c, out = Snapper(BASE4), found()
    assert step_battle_flag(c, c.ask, out) is True
    s = out.symbols[BATTLE_FLAG]
    assert (s.addr, s.size, s.mask) == (GM + FLAG_OFF, 1, 0x02) and s.evidence
    assert BATTLE_FLAG not in out.pending and len(c.asked) == 4


def test_a_profile_without_gmain_size_reads_the_default_span():
    c, out = Snapper(BASE4), found(size=4)
    assert step_battle_flag(c, c.ask, out) is True and c.reads[0] == (GM, 0x500)


def test_several_candidates_take_more_rounds_until_one_is_left():
    # bit 0x01 of byte FLAG_OFF rides along until the battle's next action menu clears it
    states = [gmain(OVER, 0), gmain(PARTY, 0), gmain(BATTLE, 0x03), gmain(PARTY, 0x03), gmain(BATTLE, 0x02)]
    c, out = Snapper(states), found()
    assert step_battle_flag(c, c.ask, out) is True
    assert out.symbols[BATTLE_FLAG].mask == 0x02 and len(c.asked) == 5 and "2 bits still fit" in c.asked[4]


def test_the_extra_round_repeats_while_several_bits_still_fit():
    # bit 0x01 survives the whole first extra round and drops on the second round's action menu
    states = [gmain(OVER, 0), gmain(PARTY, 0), gmain(BATTLE, 0x03), gmain(PARTY, 0x03),
              gmain(BATTLE, 0x03), gmain(PARTY, 0x03), gmain(OVER, 0), gmain(PARTY, 0), gmain(BATTLE, 0x02)]
    c, out = Snapper(states), found()
    assert step_battle_flag(c, c.ask, out) is True
    assert out.symbols[BATTLE_FLAG].mask == 0x02 and len(c.asked) == 9


def test_skipping_the_extra_rounds_with_several_candidates_writes_nothing():
    states = [gmain(OVER, 0), gmain(PARTY, 0), gmain(BATTLE, 0x03), gmain(PARTY, 0x03)]
    c, out = Snapper(states, ["", "", "", "", "skip"]), found()
    assert step_battle_flag(c, c.ask, out) is False
    assert BATTLE_FLAG not in out.symbols and "2 candidate bits" in out.pending[BATTLE_FLAG]


def test_skip_is_not_honoured_on_the_four_base_snapshots():
    c, out = Snapper(BASE4, ["skip"] * 4), found()
    assert step_battle_flag(c, c.ask, out) is True and len(c.reads) == 4


def test_no_candidate_writes_nothing():
    states = [gmain(OVER, 0), gmain(PARTY, 0x02), gmain(BATTLE, 0x02), gmain(PARTY, 0x02)]
    c, out = Snapper(states), found()
    assert step_battle_flag(c, c.ask, out) is False
    assert BATTLE_FLAG not in out.symbols and out.pending[BATTLE_FLAG].startswith("0 candidate bits")


@pytest.mark.parametrize("bad", range(4))
def test_a_snapshot_on_the_wrong_screen_stops_with_nothing_written(bad):
    states = list(BASE4)
    states[bad] = gmain(0x0800DEAD, 0x02)
    c, out = Snapper(states), found()
    assert step_battle_flag(c, c.ask, out) is False
    assert BATTLE_FLAG not in out.symbols and f"snapshot {bad + 1}" in out.pending[BATTLE_FLAG]
    assert len(c.asked) == bad + 1


def test_a_wrong_screen_in_an_extra_round_stops_with_nothing_written():
    states = [gmain(OVER, 0), gmain(PARTY, 0), gmain(BATTLE, 0x03), gmain(PARTY, 0x03), gmain(OVER, 0x02)]
    c, out = Snapper(states), found()
    assert step_battle_flag(c, c.ask, out) is False
    assert BATTLE_FLAG not in out.symbols and "snapshot 5" in out.pending[BATTLE_FLAG]


@pytest.mark.parametrize("missing", ["gMain", "overworld", "party_menu", "battle"])
def test_missing_prerequisites_ask_and_read_nothing(missing):
    out = found(sigs={k: v for k, v in SIGS.items() if k != missing})
    if missing == "gMain":
        del out.symbols["gMain"]
    c = Snapper([])
    assert step_battle_flag(c, c.ask, out) is False
    assert c.asked == [] and c.reads == [] and missing in out.pending[BATTLE_FLAG]


# -- registration and the CLI gate -----------------------------------------------------------------------------------
def test_battle_flag_is_an_extra_step_that_presses_nothing():
    assert "battle_flag" in EXTRA_STEPS and "battle_flag" not in PRESSING_STEPS


def test_the_cli_refuses_battle_flag_off_a_test_run(session, capsys):  # noqa: F811
    session("main-story")
    assert cli.cmd_discover(argparse.Namespace(rom_id="rom1", only="battle_flag", layout=None)) == 1
    assert "refused: battle_flag runs only on a test run" in capsys.readouterr().err


# -- Symbol.mask round trip ------------------------------------------------------------------------------------------
def _prof(**syms):
    return Profile(rom_id="t", sha1="", base="x", layout="vanilla", symbols=syms)


def test_mask_round_trips_as_hex_and_is_absent_when_none():
    d = to_dict(_prof(**{BATTLE_FLAG: Symbol(0x03000539, 1, ["e"], mask=0x02), "gMain": Symbol(GM, 1084, ["e"])}))
    assert d["symbols"][BATTLE_FLAG]["mask"] == "0x02" and "mask" not in d["symbols"]["gMain"]
    back = from_dict(d)
    assert back.symbols[BATTLE_FLAG].mask == 0x02 and back.symbols["gMain"].mask is None


def test_an_int_mask_in_a_hand_written_profile_is_kept():
    d = to_dict(_prof(x=Symbol(1, 1, [])))
    d["symbols"]["x"]["mask"] = 4
    assert from_dict(d).symbols["x"].mask == 4


# -- read_state on the battle's party screen -------------------------------------------------------------------------
FLAG_ADDR = GM + FLAG_OFF


def flag_profile(mask=0x02, with_sym=True):
    p = make_profile(symbols={BATTLE_FLAG: Symbol(FLAG_ADDR, 1, ["t"], mask=mask)} if with_sym else {})
    p.mode_signatures["party_menu"] = PARTY
    return p


def fake(cb2=PARTY, flag=0x02, **kw):
    f = Fake(cb2=cb2, **kw)
    f.mem[FLAG_ADDR] = bytes([flag])
    return f


def test_the_party_screen_with_the_bit_set_is_a_battle():
    st = read_state(fake(), flag_profile())
    assert (st.mode, st.screen) == ("battle", "party_menu")


def test_the_party_screen_with_the_bit_clear_stays_unknown():
    st = read_state(fake(flag=0xFD), flag_profile())   # every other bit set: only the mask counts
    assert (st.mode, st.screen) == ("unknown", "party_menu")


def test_without_the_symbol_the_party_screen_stays_unknown_and_nothing_more_is_read():
    f = fake()
    st = read_state(f, flag_profile(with_sym=False))
    assert (st.mode, st.screen) == ("unknown", "party_menu")


def test_a_symbol_without_a_mask_takes_the_whole_byte():
    assert read_state(fake(flag=0x80), flag_profile(mask=None)).mode == "battle"
    assert read_state(fake(flag=0x00), flag_profile(mask=None)).mode == "unknown"


def test_a_garbage_party_count_stays_unknown_with_the_bit_set():
    st = read_state(fake(count=200), flag_profile())
    assert st.mode == "unknown" and st.party == []


@pytest.mark.parametrize("cb2,mode", [(OVER, "overworld"), (BATTLE, "battle"), (0x0800BEEF, "unknown")])
def test_the_bit_changes_nothing_off_the_party_screen(cb2, mode):
    assert read_state(fake(cb2=cb2), flag_profile()).mode == mode


def test_the_extra_read_shifts_no_other_result():
    """Same state with and without the symbol on a dialogue profile (lock, menu, windows read after the fixed ranges)."""
    from tests.test_dialogue import Mem, profile
    for lock, text in ((1, "Hello\nthere"), (0, "Hi there")):
        base = profile()
        withp = profile()
        withp.symbols[BATTLE_FLAG] = Symbol(FLAG_ADDR, 1, ["t"], mask=0x02)
        m = Mem(lock=lock, text=text)
        m.mem[FLAG_ADDR] = b"\x02"
        a, b = read_state(m, base), read_state(m, withp)
        assert dataclasses.asdict(a) == dataclasses.asdict(b)
        assert a.mode == ("dialogue" if lock else "overworld")


def test_the_extra_read_stays_in_round_trip_one():
    f = fake()
    read_state(f, flag_profile())
    assert f.trips <= 2


# -- learn_move on the battle's party screen (the MCP routes it to scene_learn_move now) ------------------------------
def _party_screen(monkeypatch, vartext=""):
    from tests.test_actor import PARTY4, mk
    from tests.test_actor_learn import KNOWN
    nodes = {"pty": {"cb2": "party", "text": "What will\nHOTWINGS do?", "vartext": vartext}, "over": {"cb2": "over"}}
    f, a = mk(nodes, start="pty", party=PARTY4, known=KNOWN + ("party",), yes_no=True, forget_cursor=True,
              party_menu=True)
    ex = Executor(f, a.profile, None, reader=f.reader, battle=a)
    field = []
    monkeypatch.setattr(ex, "field_learn_move", lambda forget: field.append(forget) or {"reason": "field"})
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: GameState(
        frame=1, mode="battle", screen="party_menu", map_group=0, map_num=0, x=0, y=0))
    mcp_server._ctx.clear()
    mcp_server._ctx.update(client=f, profile=a.profile, executor=ex)
    return f, field


@pytest.fixture
def _ctx():
    mcp_server._ctx.clear()
    yield
    mcp_server._ctx.clear()


@pytest.mark.parametrize("forget", [None, 0, 2])
def test_learn_move_on_the_battle_party_screen_refuses_and_presses_nothing(monkeypatch, _ctx, forget):
    f, field = _party_screen(monkeypatch)
    r = mcp_server.learn_move(forget, "x")
    assert field == [] and r["status"] == "failed" and r["reason"] == "not_my_turn", r
    assert f.presses == [] and f.cur == "pty"


@pytest.mark.parametrize("forget", [None, 0])
def test_learn_move_on_the_battle_party_screen_ignores_a_stale_learn_question(monkeypatch, _ctx, forget):
    # gStringVar4 still holds a field learn's question (a Rare Candy before the battle): the party screen is no prompt
    f, field = _party_screen(monkeypatch, vartext="Delete a move to make\nroom for Ember?")
    r = mcp_server.learn_move(forget, "x")
    assert f.presses == [] and f.cur == "pty", (f.presses, r)
    assert r["status"] == "failed" and r["reason"] in ("not_my_turn", "unknown_screen"), r
