"""Note 372: a battle's first action menu can open a moment before a seat's moves (gBattleMons and the party struct)
read whole; `_settled_field` polls idle (never pressing) up to SETTLE_FRAMES for them."""
import pipeline.battle.doubles as doubles
from pipeline.battle.actor import BattleActor
from tests.helpers.fake_battle import FakeBattle, bmon, make_profile
from tests.test_actor_doubles_views import Tables
from tests.test_doubles_entry import KNOWN, PARTY, mon
from tests.test_doubles_turn import TACKLE_L, TACKLE_R, nodes
from tests.test_preview import FakeCalc

NO_MOVES = (0, 0, 0, 0)
UNREAD = "moves read none (unread)"


class Settling(FakeBattle):
    """KNOT (battler 2, personality 0xA2) reads no moves, in battle and in the party, while frame < `until`
    (or always with `forever`); entering node `arm` starts a 20-frame glitch there."""
    until, arm, forever = 0, None, False

    def __init__(self, *a, **kw):
        self.key_frames = []
        super().__init__(*a, **kw)

    def _mem(self):
        if not (self.forever or self.frame < self.until):
            return super()._mem()
        ally, party = self.ally, self.party
        self.ally = mon("Knot", 0xA2, NO_MOVES)
        self.party = [dict(p, moves=NO_MOVES, pp=NO_MOVES) if p["personality"] == 0xA2 else p for p in party]
        try:
            return super()._mem()
        finally:
            self.ally, self.party = ally, party

    def _enter(self, name):
        super()._enter(name)
        if name == self.arm:
            self.until = self.frame + 20

    def _key(self, key):
        self.key_frames.append(self.frame)
        super()._key(key)


def mk(start="act", *, party=None, ally=None, **glitch):
    f = Settling(nodes(), start, trainer=True, double=True, party=[dict(p) for p in (party or PARTY)],
                 player=mon("Gale", 0xA0, (1, 3, 4, 107)), foe=mon("FoeA", 0xB0),
                 ally=ally or mon("Knot", 0xA2), foe2=mon("FoeB", 0xB2))
    for k, v in glitch.items():
        setattr(f, k, v)
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True)
    return f, BattleActor(f, p, Tables(), calc=FakeCalc(), reader=f.reader)


def warnings(r):
    return r["state_summary"].get("warnings", [])


def test_a_seat_that_reads_whole_after_20_frames_is_waited_for_pressing_nothing():
    f, a = mk(until=20, arm="nxt")              # unread at the call's first menu and again at the next one
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r            # the right's Tackle order accepted
    assert f.key_frames[0] >= 20 and f.cur == "nxt"                    # no key during the wait
    s = r["state_summary"]
    assert [m["move"] for m in s["mine"]["right"]] == ["Tackle"], s
    assert not any(UNREAD in w for w in warnings(r)), warnings(r)


def test_a_normal_turn_waits_no_extra_frame(monkeypatch):
    f, a = mk()
    a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    monkeypatch.setattr(doubles, "SETTLE_FRAMES", 0)
    g, b = mk()
    b.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert f.frame == g.frame and f.presses == g.presses


def test_a_seat_empty_past_the_limit_keeps_the_warning_and_the_refusal():
    f, a = mk(forever=True)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "illegal_action"), r
    assert [x["pos"] for x in r["refused"]] == ["right"] and f.presses == [] and f.frame <= doubles.SETTLE_FRAMES
    f, a = mk(forever=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.presses == [], r
    assert any(UNREAD in w for w in warnings(r)), warnings(r)
    assert f.frame <= doubles.SETTLE_FRAMES


def test_a_fainted_or_empty_seat_is_not_waited_on():
    """KNOT reads no moves in battle or the party, but it is fainted (or its position empty): no wait."""
    party = [dict(p, hp=0, moves=NO_MOVES, pp=NO_MOVES) if p["personality"] == 0xA2 else dict(p) for p in PARTY]
    dead = bmon(3, hp=0, moves=NO_MOVES, pp=NO_MOVES, name="Knot", types=(1, 1, 10), personality=0xA2)
    for empty in (False, True):
        f, a = mk(party=party, ally=dead)
        if empty:
            f.ally = None
        r = a.battle_turn({"advance": True})
        assert (r["status"], r["reason"]) == ("done", "turn") and f.presses == [], r
        assert f.frame == 0, (empty, f.frame)
