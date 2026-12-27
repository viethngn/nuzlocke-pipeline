"""D-233..D-235: doubles recording fixes (live-run notes 382/387, 399, 391).

- D-233: a double's pages are observed once, from `_fscreen` reads only (no A B A B when the page moves between
  `read_screen` and `read_field_screen`); prompts still stop the drive.
- D-234: a spread move's second KO keeps its attacker; single-target, ally and self moves never lend theirs.
- D-235: battle moves cut at the first empty slot; the settle waits (no presses, <= 240 frames) for party-equal moves.
"""
import struct
from types import SimpleNamespace as NS

import pytest

import pipeline.battle.actor as actor_mod
import pipeline.battle.doubles as doubles
from pipeline.battle.actor import BattleActor
from pipeline.battle.hits_doubles import FieldHitTracker
from pipeline.battle.state import decode_battle_mon
from tests.helpers.fake_battle import LAY, FakeBattle, FakeTables, bmon, both_paths, make_profile, text  # noqa: F401
from tests.test_actor_doubles_views import Tables
from tests.test_doubles_entry import KNOWN, PARTY, mon
from tests.test_doubles_turn import TACKLE_L, TACKLE_R, mk, nodes
from tests.test_hits import MOVES
from tests.test_hits_doubles import field
from tests.test_preview import FakeCalc

pytestmark = pytest.mark.usefixtures("both_paths")


# -- D-233: forward-only observation -----------------------------------------------------------------------------
def foe(name, pv, hp):
    return bmon(3, hp=hp, name=name, types=(1, 1, 10), personality=pv, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0))


@pytest.fixture
def lagging_screen(monkeypatch):
    """`read_screen` sees the text page of its previous call when the game has paged on since: the page changes
    between the actor's `read_screen` and the doubles code's `read_field_screen` (382/387)."""
    orig, stale = actor_mod.read_screen, []

    def page(client, n):
        return n is not None and "text" in client.nodes[n] and "ctrls" not in client.nodes[n]

    def read(client, profile, texts):
        cur, prev = client.cur, getattr(client, "prev", None)
        if prev and prev != cur and page(client, prev) and page(client, cur):
            stale.append(prev)
            client.cur = prev
            try:
                return orig(client, profile, texts)
            finally:
                client.cur = client.prev = cur
        client.prev = cur
        return orig(client, profile, texts)

    monkeypatch.setattr(actor_mod, "read_screen", read)
    return stale


def turn_with_faint():
    n = nodes(t1=text("GALE used\nTackle!", "t1f"), t1f=text("The opposing FOEB\nfainted!", "t2"),
              t2=text("KNOT used\nTackle!", "t2x"), t2x=text("It's super\neffective!", "nxt"))
    f, a = mk(n)
    enter = f._enter

    def _enter(name):
        enter(name)
        if name == "t1f":
            f.foe2 = foe("FoeB", 0xB2, 0)
        if name == "t2x":
            f.foe = foe("FoeA", 0xB0, 10)
    f._enter = _enter
    return f, a


def test_a_page_moving_between_the_two_reads_is_logged_and_fed_once(lagging_screen):
    f, a = turn_with_faint()
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert lagging_screen, "the fake never served a stale page"
    lines = r["hint"].splitlines()
    assert lines == ["GALE used Tackle!", "The opposing FOEB fainted!", "KNOT used Tackle!", "It's super effective!"]
    kos = [e for e in r["new_events"] if e["type"] == "ko"]
    assert [(e["pos"], e["hit"]["move"]) for e in kos] == [("foe_right", "Tackle")]
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert [(h["attacker_pos"], h["target_pos"], h["damage"]) for h in hits] == [("left", "foe_right", 18),
                                                                               ("right", "foe_left", 8)]


def test_a_doubles_learn_move_prompt_still_stops_the_drive(monkeypatch):
    monkeypatch.setattr(actor_mod, "move_learn_packet", lambda *a, **kw: {"packet": "L"})
    n = nodes(t2=text("KNOT used\nTackle!", "learn1"), learn1=text("KNOT is trying to\nlearn Ember.", "cant"),
              cant=text("But, KNOT can't learn\nmore than four moves.", "prompt"),
              prompt={"ctrl": "yesno", "text": "Delete a move to make\nroom for Ember?", "on": {}})
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True, yes_no=True)
    f, a = mk(n, profile=p)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"], r.get("prompt_kind")) == ("interrupted", "choice_prompt", "learn_move"), r
    assert f.cur == "prompt" and f.presses[-1][0] == "cant"          # nothing pressed at the prompt
    assert "Delete a move to make room for Ember?" in r["hint"].splitlines()   # the prompt page is logged


# -- D-234: a spread move's second KO --------------------------------------------------------------------------------
ROWS = {**MOVES, "Discharge": NS(target=32, secondary=[]), "Rock Slide": NS(target=8, secondary=[]),
        "Tackle": NS(target=0, secondary=[]), "Helping Hand": NS(target=128, secondary=[])}
NAMES = ("SPARK", "JETTY", "PIDGEOT", "PELIPPER")


def feed(pages):
    t = FieldHitTracker(lambda: None, lambda m: "EFFECT_HIT", move_row=ROWS.get)
    ev = []
    for txt, s in pages:
        ev += t.feed(txt, s)
    return ev, t.take_hits()


def f_(**hp):
    return field(names=NAMES, **hp)


def test_e009162_discharge_kos_both_foes():
    ev, hits = feed([("SPARK used Discharge!", f_()), ("Foe PIDGEOT fainted!", f_(fl=0)),
                     ("It doesn't affect JETTY…", f_(fl=0)), ("It's super effective!", f_(fl=0)),
                     ("Foe PELIPPER fainted!", f_(fl=0, fr=0))])
    kos = [e for e in ev if e["type"] == "ko"]
    assert [(e["pos"], e["hit"]["move"], e["hit"]["attacker_pos"]) for e in kos] == [
        ("foe_left", "Discharge", "left"), ("foe_right", "Discharge", "left")]
    first, second = kos[0]["hit"], kos[1]["hit"]
    assert (first["hp_before"], first["hp_after"], first["unknown"]) == (20, 0, [])
    assert (second["target_pos"], second["target"], second["hp_before"], second["hp_after"]) == (
        "foe_right", "PELIPPER", 20, 0)                                        # its HP as Discharge began (406)
    assert (second["damage"], second["effectiveness"], second["crit"], second["missed"]) == (20, None, None, False)
    assert second["unknown"] == ["effectiveness", "crit"]
    assert [h["target_pos"] for h in hits] == ["foe_left", "foe_right"]      # the second KO is a hit record too


def test_a_single_target_moves_later_faint_is_not_attributed():
    ev, _ = feed([("SPARK used Tackle!", f_()), ("Foe PIDGEOT fainted!", f_(fl=0)),
                  ("Foe PELIPPER fainted!", f_(fl=0, fr=0))])
    kos = [e for e in ev if e["type"] == "ko"]
    assert kos[0]["hit"]["move"] == "Tackle" and kos[0]["pos"] == "foe_left"
    assert kos[1]["pos"] == "foe_right" and kos[1]["hit"].get("move") != "Tackle"


def test_a_foes_only_spread_never_reaches_the_ally():
    ev, _ = feed([("SPARK used Rock Slide!", f_()), ("Foe PIDGEOT fainted!", f_(fl=0)),
                  ("JETTY fainted!", f_(fl=0, right=0))])
    faint = next(e for e in ev if e["pos"] == "right")
    assert faint["hit"].get("move") != "Rock Slide"


def discharge_closed():
    """A tracker past e009162's first faint page: Discharge's record closed, PELIPPER not yet at 0."""
    t = FieldHitTracker(lambda: None, lambda m: "EFFECT_HIT", move_row=ROWS.get)
    for txt, s in [("SPARK used Discharge!", f_()), ("Foe PIDGEOT fainted!", f_(fl=0))]:
        t.feed(txt, s)
    return t


@pytest.mark.parametrize("move, pos", [("Helping Hand", "right"), ("Helping Hand", "foe_right"),
                                       ("Bulk Up", "left"), ("Bulk Up", "foe_right"), ("Tackle", "foe_right"),
                                       ("Discharge", "left")])
def test_spread_hit_never_lends_a_single_ally_or_self_move_nor_to_the_attacker(move, pos):
    t = discharge_closed()
    snap = f_(fl=0, fr=0, right=0, left=0)
    assert t._spread_hit("foe_right", snap) is not None       # the real move reaches foe_right
    t._move = {**t._move, "move": move}
    assert t._spread_hit(pos, snap) is None


@pytest.mark.parametrize("spared", ["Foe PELIPPER avoided the attack!", "It doesn't affect Foe PELIPPER…"])
def test_a_spread_move_that_missed_the_seat_never_takes_its_later_faint(spared):
    ev, _ = feed([("SPARK used Discharge!", f_()), ("Foe PIDGEOT fainted!", f_(fl=0)), (spared, f_(fl=0)),
                  ("Foe PELIPPER fainted!", f_(fl=0, fr=0))])         # fainted to something unread (weather)
    ko = next(e for e in ev if e.get("pos") == "foe_right")
    assert ko["hit"].get("move") != "Discharge"


def test_spread_hit_needs_the_seat_alive_as_the_move_began():
    t = FieldHitTracker(lambda: None, lambda m: "EFFECT_HIT", move_row=ROWS.get)
    for txt, s in [("SPARK used Discharge!", f_(fr=0)), ("Foe PIDGEOT fainted!", f_(fl=0, fr=0))]:
        t.feed(txt, s)
    assert t._spread_hit("foe_right", f_(fl=0, fr=0)) is None


# -- D-235: packed moves and the settle -----------------------------------------------------------------------------
def test_decode_cuts_moves_at_the_first_empty_slot():
    m = decode_battle_mon(bmon(moves=(5, 0, 7, 0), pp=(1, 0, 2, 0)), LAY, FakeTables())
    assert [x["id"] for x in m.moves] == [5]


TRANSFORMED = 1 << 21


def knot(moves, *, status2=0):
    b = bytearray(mon("Knot", 0xA2, moves))
    struct.pack_into("<I", b, LAY["status2"], status2)
    return bytes(b)


class Partial(FakeBattle):
    """KNOT's battle struct reads only its first move while frame < `until` (or always with `forever`); its party mon
    knows Tackle and move 3 throughout (a switch-in read mid-update: note 391)."""
    until, forever, status2 = 0, False, 0

    def __init__(self, *a, **kw):
        self.key_frames = []
        super().__init__(*a, **kw)

    def _mem(self):
        whole = not (self.forever or self.frame < self.until)
        self.ally = knot((1, 3, 0, 0) if whole else (1, 0, 0, 0), status2=self.status2)
        return super()._mem()

    def _key(self, key):
        self.key_frames.append(self.frame)
        super()._key(key)


def settle(**kw):
    party = [dict(p, moves=(1, 3, 0, 0), pp=(10, 10, 0, 0)) if p["personality"] == 0xA2 else dict(p) for p in PARTY]
    f = Partial(nodes(), "act", trainer=True, double=True, party=party, player=mon("Gale", 0xA0, (1, 3, 4, 0)),
                foe=mon("FoeA", 0xB0), ally=knot((1, 3, 0, 0)), foe2=mon("FoeB", 0xB2))
    for k, v in kw.items():
        setattr(f, k, v)
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True)
    a = BattleActor(f, p, Tables(), calc=FakeCalc(), reader=f.reader)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.presses == [], r
    return f, r


def test_the_settle_waits_while_battle_moves_differ_from_the_party_and_stops_when_equal():
    f, r = settle(until=50)
    assert 50 <= f.frame < 50 + doubles.D_IDLE
    assert len(r["state_summary"]["mine"]["right"]) == 2, r["state_summary"]
    g, _ = settle()
    assert g.frame == 0                                  # equal from the start: no wait


def test_a_transformed_seat_is_not_waited_on():
    f, _ = settle(forever=True, status2=TRANSFORMED)
    assert f.frame == 0


def test_the_window_caps_at_240_frames_with_no_presses():
    assert doubles.SETTLE_FRAMES == 240
    f, _ = settle(forever=True)
    assert doubles.SETTLE_FRAMES <= f.frame < doubles.SETTLE_FRAMES + doubles.D_IDLE and f.key_frames == []


def test_the_unread_moves_warning_says_they_are_re_read():
    from tests.test_doubles_settle import mk as settling
    _, a = settling(forever=True)
    r = a.battle_turn({"advance": True})
    assert any("(re-read on the next call)" in w for w in r["state_summary"].get("warnings", [])), r
