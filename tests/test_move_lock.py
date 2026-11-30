"""Move locks (live note 352): Encore/Disable held to the game's end line, move_lock, battle_preview `lock`."""
from pipeline.battle.condition_rules import move_lock
from pipeline.battle.conditions import Conditions, ConditionsTracker, Entry
from pipeline.battle.preview import battle_preview
from tests.test_preview import FakeCalc, T, bmon, state


def tracker(*lines):
    t = ConditionsTracker()
    t.set_names(you="Bowline", foe="Shuckle")
    for ln in lines:
        t.feed(ln)
    return t


def _mv(name, category="Physical", type_="Normal", power=40):
    return {"name": name, "pp": 10, "type": type_, "category": category, "power": power, "accuracy": 100}


def mon(*moves, **kw):
    m = bmon(1, **kw)
    m.moves = [_mv(*x) if isinstance(x, tuple) else _mv(x) for x in moves]
    return m


def cond(side="you", last=None, first=None, **vols):
    c = Conditions()
    c.vol[side].update(vols)
    c.last_move["you"], c.first_move["you"] = last, first
    return c


# -- tracker: Encore / Disable held past the countdown ------------------------------------------
def test_encore_held_past_countdown_until_end_line():
    t = tracker("Bowline used Gust!", "Wild Shuckle used Encore!", "Bowline got an ENCORE!")
    assert t.export().get("you", "encore") is not None
    t.end_turn(); t.end_turn()
    e = t.export().get("you", "encore")
    assert (e.turns, e.approx) == (1, False)
    t.end_turn()
    e = t.export().get("you", "encore")
    assert e is not None and (e.turns, e.approx) == (1, True)
    t.end_turn(); t.end_turn()
    e = t.export().get("you", "encore")
    assert e is not None and (e.turns, e.approx) == (1, True) and e.move == "gust"
    t.feed("Bowline's ENCORE ended!")
    assert not t.export().has("you", "encore")


def test_disable_held_past_countdown_until_end_line():
    t = tracker("Bowline's GUST was disabled!")
    e = t.export().get("you", "disable")
    start = e.turns
    for _ in range(start - 1):
        t.end_turn()
    e = t.export().get("you", "disable")
    assert (e.turns, e.approx) == (1, False)
    t.end_turn()
    e = t.export().get("you", "disable")
    assert e is not None and (e.turns, e.approx) == (1, True)
    t.end_turn(); t.end_turn()
    assert t.export().get("you", "disable").approx
    t.feed("Bowline is disabled no more!")
    assert not t.export().has("you", "disable")


def test_taunt_still_dropped_at_zero():
    t = tracker("Bowline fell for the Taunt!")
    n = t.export().get("you", "taunt").turns
    for _ in range(n):
        t.end_turn()
    assert not t.export().has("you", "taunt")


def test_held_encore_and_disable_cleared_by_switch_or_faint():
    t = tracker("Bowline used Gust!", "Bowline got an ENCORE!", "Bowline's GUST was disabled!")
    for _ in range(6):
        t.end_turn()
    assert t.export().has("you", "encore") and t.export().has("you", "disable")
    t.feed("Bowline, come back!")
    c = t.export()
    assert not c.has("you", "encore") and not c.has("you", "disable")
    t2 = tracker("Bowline used Gust!", "Bowline got an ENCORE!", "Bowline's GUST was disabled!")
    for _ in range(6):
        t2.end_turn()
    t2.feed("Bowline fainted!")
    c = t2.export()
    assert not c.has("you", "encore") and not c.has("you", "disable")


# -- move_lock ---------------------------------------------------------------------------------
def test_encore_forces_the_move_with_its_turns():
    m = mon(("Gust", "Special", "Flying"), "Tackle")
    assert move_lock(m, cond(encore=Entry(turns=2, move="gust"))) == {"by": "Encore", "forced": "Gust", "turns": 2}
    assert move_lock(m, cond(encore=Entry(turns=1, approx=True, move="gust")))["turns"] == "≈1"


def test_taunt_blocks_status_moves():
    m = mon("Tackle", ("Morning Sun", "Status"))
    out = move_lock(m, cond(taunt=Entry(turns=2)))
    assert set(out["blocked"]) == {"Morning Sun"} and "Taunt" in out["blocked"]["Morning Sun"]
    assert out["turns"] == {"taunt": 2}


def test_disable_torment_imprison_block():
    m = mon("Tackle", "Scratch")
    assert set(move_lock(m, cond(disable=Entry(turns=3, move="tackle")))["blocked"]) == {"Tackle"}
    assert set(move_lock(m, cond(last="Tackle", torment=Entry()))["blocked"]) == {"Tackle"}
    out = move_lock(m, cond(side="foe", imprison=Entry()), opp_mon=mon("Tackle"))
    assert set(out["blocked"]) == {"Tackle"} and "Imprison" in out["blocked"]["Tackle"]


def test_rampage_bide_two_turn_forced():
    m = mon("Outrage", "Tackle")
    assert move_lock(m, cond(last="outrage", thrashing=Entry())) == {"by": "rampage", "forced": "Outrage"}
    assert move_lock(m, cond(bide=Entry()))["forced"] == "Bide"
    out = move_lock(m, cond(semi_invulnerable=Entry(move="Fly", state="air")))
    assert out["by"] == "two-turn move" and out["forced"] == "Fly"


def test_recharging_wins_over_choice_and_encore():
    m = mon("Hyper Beam", "Tackle", item="Choice Band")
    c = cond(first="Hyper Beam", recharging=Entry(), encore=Entry(turns=2, move="hyper beam"))
    assert move_lock(m, c) == {"by": "recharging", "skips_turn": True}


def test_choice_band_locks_first_move():
    m = mon("Tackle", "Scratch", item="Choice Band")
    assert move_lock(m, cond(first="Tackle")) == {"by": "Choice lock", "forced": "Tackle"}


def test_nothing_limits():
    m = mon("Tackle")
    assert move_lock(m, Conditions()) is None
    assert move_lock(m, None) is None
    assert move_lock(None, cond(taunt=Entry(turns=2))) is None


# -- battle_preview ------------------------------------------------------------------------------
def _preview(c, moves=(1, 2)):
    s = state(bmon(1, moves=moves), bmon(2, moves=(1,)))
    s.conditions = c
    return battle_preview(s, T, FakeCalc())


def test_preview_encore_lock_blocks_other_rows():
    p = _preview(cond(encore=Entry(turns=2, move="tackle")))
    assert p["lock"] == {"by": "Encore", "forced": "Tackle", "turns": 2}
    rows = {r["move"]: r for r in p["mine"]}
    assert "blocked" not in rows["Tackle"] and "Encore" in rows["Ember"]["blocked"]


def test_preview_rampage_lock_blocks_other_rows():
    p = _preview(cond(last="tackle", thrashing=Entry()))
    assert p["lock"]["by"] == "rampage" and p["lock"]["forced"] == "Tackle"
    rows = {r["move"]: r for r in p["mine"]}
    assert "blocked" not in rows["Tackle"] and rows["Ember"]["blocked"] == "rampage: must use Tackle"


def test_preview_recharging_blocks_all_rows():
    p = _preview(cond(recharging=Entry()))
    assert p["lock"] == {"by": "recharging", "skips_turn": True}
    assert all(r["blocked"] == "recharging: no move this turn" for r in p["mine"])


def test_preview_no_lock_key_without_a_lock():
    assert "lock" not in _preview(Conditions())


def test_choice_lock_in_compact_unchanged():
    assert Conditions().compact({"you": "ember"})["choice_lock"] == {"you": "ember"}
    assert "choice_lock" not in Conditions().compact()
    s = state(bmon(1, moves=(1, 2), item="Choice Band"), bmon(2, moves=(1,)))
    s.conditions = cond(first="Tackle")
    p = battle_preview(s, T, FakeCalc())
    assert p["conditions"]["choice_lock"] == {"you": "Tackle"}
    assert p["lock"] == {"by": "Choice lock", "forced": "Tackle"}
