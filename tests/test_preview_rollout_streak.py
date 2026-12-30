"""Rollout's streak is known unless there is a reason (note 373): per-battler chains in doubles, the reason in the row."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.actor import BattleActor
from pipeline.battle.conditions import Conditions, ConditionsTracker, Entry, conditions_from_state
from pipeline.battle.matchup import boss_matchup
from pipeline.battle.preview import battle_preview
from pipeline.battle.seats import MOVE_TARGET
from pipeline.rom.tables import Move
from tests.helpers.fake_battle import FakeBattle, make_profile
from tests.test_actor import tables as actor_tables
from tests.test_conditions_actor import seed_turn
from tests.test_matchup import R9, Tables as MatchupTables, foe, member
from tests.test_preview import MOVES as SINGLE_MOVES, T, FakeCalc, bmon, state
from tests.test_preview_doubles import MOVES, field_state, mon, preview

ROCK, FLYING = 6, 3
MOVES.setdefault(110, Move(110, "Rollout", ROCK, 0, 30, 90, 20, effect_name="EFFECT_ROLLOUT",
                           target=MOVE_TARGET["selected"]))
MOVES.setdefault(113, Move(113, "Wing Attack", FLYING, 0, 60, 100, 35, effect_name="EFFECT_HIT",
                           target=MOVE_TARGET["selected"]))


def tracked(*lines_per_turn):
    """A tracker export after the given turns (each a list of text lines)."""
    t = ConditionsTracker()
    for lines in lines_per_turn:
        for ln in lines:
            t.feed(ln)
        t.end_turn()
    return t.export()


def double(conds, foe_left="Marill", foe_right="Skarmory"):
    fs = field_state(left=mon("Gale", (110,)), right=mon("Knot", (110,)),
                     foe_left=mon(foe_left, (110, 113)), foe_right=mon(foe_right, (110, 113)))
    return preview(replace(fs, conditions=conds))


def foe_roll(out, pos):
    return next(r for r in out["theirs"][pos] if r["move"] == "Rollout")["vs"]["left"]


def test_turn_one_double_foe_rollout_is_x1_and_grows():
    r = foe_roll(double(ConditionsTracker().export()), "foe_left")
    assert r["power_assumed"] == "x1: its next use in a row" and r["grows_to"] > r["maxPct"]


def test_a_partners_move_between_does_not_break_the_chain():
    c = tracked(["Foe MARILL used Rollout!", "Foe SKARMORY used Wing Attack!"], ["Foe MARILL used Rollout!"])
    out = double(c)
    assert foe_roll(out, "foe_left")["power_assumed"] == "x4: its next use in a row"
    assert foe_roll(out, "foe_right")["power_assumed"] == "x1: its next use in a row"


def test_a_miss_ends_that_battlers_chain():
    c = tracked(["Foe MARILL used Rollout!"], ["Foe MARILL used Rollout!", "Foe MARILL's attack missed!"])
    assert foe_roll(double(c), "foe_left")["power_assumed"].startswith("x1:")


def test_a_faint_or_switch_restarts_only_that_battler():
    both = ["Foe MARILL used Rollout!", "Foe SKARMORY used Rollout!"]
    c = tracked(both, both, ["Foe MARILL fainted!"])
    assert c.by_name.get(("foe", "marill"), ("", 0))[1] == 0 and c.by_name[("foe", "skarmory")] == ("rollout", 2)
    out = double(c, foe_left="Sandshrew")                                      # the replacement: no chain
    assert foe_roll(out, "foe_left")["power_assumed"].startswith("x1:")
    assert foe_roll(out, "foe_right")["power_assumed"] == "x4: its next use in a row"
    c = tracked(both, both, ["YOUNGSTER JOEY withdrew MARILL!", "YOUNGSTER JOEY sent out SANDSHREW!"])
    out = double(c, foe_left="Sandshrew")
    assert foe_roll(out, "foe_left")["power_assumed"].startswith("x1:")
    assert foe_roll(out, "foe_right")["power_assumed"] == "x4: its next use in a row"


def test_two_foes_sharing_a_name_are_assumed_at_the_top_with_the_reason():
    c = tracked(["Foe MARILL used Rollout!"])
    r = foe_roll(double(c, foe_left="Marill", foe_right="Marill"), "foe_left")
    assert r["power_assumed"].startswith("x16:") and "share a name" in r["power_assumed"]


def test_a_restart_with_no_log_is_assumed_at_the_top_with_the_reason():
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.log_battle = lambda: None
    a._begin({"type": "battle_turn"})
    c = a.conditions.export()
    assert c.streak_why["foe"] == "a restart mid-battle with no log to replay"
    r = foe_roll(double(c), "foe_left")
    assert r["power_assumed"].startswith("x16:") and "a restart mid-battle with no log to replay" in r["power_assumed"]


def _single(conds):
    st = state(bmon(1, moves=(15,)), bmon(2, moves=(15,)))
    st.conditions = conds
    return battle_preview(st, T, FakeCalc())["theirs"][0]


def test_singles_known_rows_unchanged_and_unknown_rows_say_why():
    assert _single(Conditions(streak={"you": ("", 0), "foe": ("rollout", 2)}))["power_assumed"] == \
        "x4: its next use in a row"
    r = _single(conditions_from_state(state(bmon(1), bmon(2))))
    assert r["maxPct"] == 960 and r["power_assumed"].startswith("x16:") and "no battle text was read" in r["power_assumed"]
    t = ConditionsTracker()
    t.restore_note = "log incomplete"
    assert "misses some text" in _single(t.export())["power_assumed"]


def test_boss_matchup_foe_rollout_starts_at_x1_and_grows():
    boss = {"team": [foe("Makuhita", ["Rollout"], ability="Thick Fat")]}
    best = boss_matchup(boss, [member(51, "Tern", [12])], MatchupTables(), FakeCalc(), R9)[0]["vs"][0]["foe_best"]
    assert best["move"] == "Rollout" and best["power_assumed"] == "x1: its next use in a row"
    assert best["grows_to"] > best["maxPct"]


TWIN = "share a name"


def _actor():
    f = FakeBattle(seed_turn(), "act")
    return BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)


def _read(a, foe_left="Geodude", foe_right="Geodude", left="Gale", right="Knot", foe_right_hp=40):
    """The actor's doubles read (`_tracked` fills `twins`), then the preview of it."""
    fs = field_state(left=mon(left, (110,)), right=mon(right, (110,)), foe_left=mon(foe_left, (110, 113)),
                     foe_right=mon(foe_right, (110, 113), hp=foe_right_hp))
    return preview(a._tracked(fs))


def _feed(a, *lines):
    for ln in lines:
        a.conditions.feed(ln)
    a.conditions.end_turn()


def test_two_foes_sharing_a_name_read_by_the_actor_are_unknown():
    a = _actor()
    out = _read(a)
    assert ("foe", "geodude") in a.conditions.twins
    assert TWIN in foe_roll(out, "foe_left")["power_assumed"] and TWIN in foe_roll(out, "foe_right")["power_assumed"]


def test_a_twins_faint_keeps_the_survivors_chain_unknown():
    a = _actor()
    _read(a)
    _feed(a, "Foe GEODUDE used Rollout!", "Foe GEODUDE used Rollout!")
    _feed(a, "Foe GEODUDE fainted!")
    r = foe_roll(_read(a, foe_right_hp=0), "foe_left")                 # the survivor alone on the side
    assert TWIN in r["power_assumed"] and not r["power_assumed"].startswith("x1:")


def test_a_later_foe_of_another_name_is_tracked_and_the_twin_name_stays_unknown():
    a = _actor()
    _read(a)
    _feed(a, "Foe GEODUDE fainted!")
    _feed(a, "Foe ONIX used Rollout!")
    out = _read(a, foe_right="Onix")
    assert foe_roll(out, "foe_right")["power_assumed"] == "x2: its next use in a row"
    assert TWIN in foe_roll(out, "foe_left")["power_assumed"]


def test_a_new_battle_tracks_the_name_again():
    a = _actor()
    _read(a)
    a.conditions.reset()
    assert not a.conditions.twins
    _feed(a, "Foe GEODUDE used Rollout!")
    r = foe_roll(_read(a, foe_right="Onix"), "foe_left")
    assert r["power_assumed"] == "x2: its next use in a row"


def test_the_same_name_on_opposite_sides_is_not_a_twin():
    a = _actor()
    _feed(a, "Foe GEODUDE used Rollout!")
    out = _read(a, left="Geodude", foe_right="Onix")
    assert not a.conditions.twins
    assert foe_roll(out, "foe_left")["power_assumed"] == "x2: its next use in a row"


def test_two_of_ours_sharing_a_name_count_as_twins():
    a = _actor()
    _read(a, left="Tide", right="Tide", foe_right="Onix")
    assert a.conditions.twins == {("you", "tide")}


class PowerCalc(FakeCalc):
    def calc(self, a, d, m, field=None):
        return {**super().calc(a, d, m, field), "koChance": {"text": f"KO at {m['overrides']['basePower']}"}}


@pytest.mark.parametrize("side", ["you", "foe"])
@pytest.mark.parametrize("streak, locked, curl, times", [
    (("", 0), False, False, 1), (("", 0), False, True, 2),
    (("rollout", 1), True, False, 2), (("rollout", 1), True, True, 4), (("rollout", 4), True, False, 16),
    (("rollout", 4), True, True, 32),
    (("rollout", 3), False, False, 1), (("rollout", 3), False, True, 2),       # its miss page was not read
    (("rollout", 5), False, False, 1), (("rollout", 5), False, True, 2),       # the fifth hit ended it
    (None, False, False, 1)])
def test_rollout_numbers_are_those_of_the_very_next_use(side, streak, locked, curl, times):
    kw = {s: {"multiple_turns": locked} if s == side else {} for s in ("you", "foe")}
    st = state(bmon(1, moves=(15,), **kw["you"]), bmon(2, moves=(15,), **kw["foe"]))
    st.conditions = Conditions(streak={"you": ("", 0), "foe": ("", 0), side: streak})
    if curl:
        st.conditions.vol[side]["defense_curl"] = Entry()
    r = battle_preview(st, T, PowerCalc())["mine" if side == "you" else "theirs"][0]
    assert (r["minPct"], r["maxPct"], r["ko"]) == (51 * times, 60 * times, f"KO at {30 * times}")


@pytest.mark.parametrize("streak, volatile, least", [
    (("rollout", 3), {}, 8), (None, {}, 16), (None, {"multiple_turns": True}, 16),    # RAM says nothing, or locked
    # locked in, no hit counted: our own miss page, our "used" page lost, ended its chain in the text
    (("rollout", 0), {"multiple_turns": True}, 2)])
def test_a_foes_rollout_is_not_understated(streak, volatile, least):
    st = state(bmon(1), bmon(2, moves=(15,), **volatile))
    st.conditions = Conditions(streak={"you": ("", 0), "foe": streak})
    assert battle_preview(st, T, FakeCalc())["theirs"][0]["maxPct"] >= 60 * least


def test_our_rollout_after_an_unread_miss_is_never_shown_above_what_is_known():
    """e000340: two Rollouts, then "Atlas's attack missed!" with no "used" page of its own: the next one hit at x2."""
    c = tracked(["Atlas used DEFENSE CURL!"], ["Atlas used ROLLOUT!", "Atlas used ROLLOUT!", "The opposing SPEAROW used FURY ATTACK!",
                                              "Atlas's attack missed!"])
    assert c.streak["you"] == ("rollout", 0)

    class Inferred(type(T)):
        profile = NS(symbols={"gBattleMons": NS(evidence=["inferred status2 (zero at discovery)"])},
                     mechanics={"gen": 9, "move_fields": {"kind": "verified"}})
    for conds in (c, Conditions(streak={"you": ("rollout", 2), "foe": ("", 0)})):      # e000332: no miss page either
        conds.vol["you"]["defense_curl"] = Entry()
        st = state(bmon(1, moves=(15,), multiple_turns=False), bmon(2))
        st.conditions = conds
        row = battle_preview(st, Inferred(), FakeCalc())["mine"][0]
        assert row["maxPct"] == 120 and row["power_assumed"].startswith("x2")
    assert "not known" in row["power_assumed"] and "next_hit" not in row


def test_the_engines_own_layout_confirms_an_inferred_status2():
    from pipeline.battle.conditions import status2_confirmed
    from pipeline.rom.layout import load_layout
    p = NS(rom_id="t", layout="expansion", mechanics={"engine": "pokeemerald-expansion 1.15.2"},
           symbols={"gBattleMons": NS(evidence=["inferred (zero at discovery): item, status1, status2"])})
    s = load_layout(p).structs["battle_pokemon"]
    lay = {"personality": s["personality"], "status1": s["status1"], "status2": s["volatiles"], "otId": s["ot_id"]}
    p.layouts = {"BattlePokemon": lay}
    assert status2_confirmed(p)
    p.layouts = {"BattlePokemon": {**lay, "otId": lay["otId"] - 4}}
    assert not status2_confirmed(p)


def test_a_foes_rollout_keeps_the_texts_chain_while_status2_is_not_confirmed():
    class Inferred(type(T)):
        profile = NS(symbols={"gBattleMons": NS(evidence=["inferred status2 (zero at discovery)"])}, mechanics={})
    st = state(bmon(1), bmon(2, moves=(15,), multiple_turns=False))
    st.conditions = Conditions(streak={"you": ("", 0), "foe": ("rollout", 3)})
    assert battle_preview(st, Inferred(), FakeCalc())["theirs"][0]["power_assumed"].startswith("x8")


# -- status2 on 1.15.2, and what the two ROMs without that layout do -------------------------------------------------
class NotConfirmed(type(T)):
    profile = NS(symbols={"gBattleMons": NS(evidence=["inferred status2 (zero at discovery)"])},
                 mechanics={"gen": 9, "move_fields": {"kind": "verified"}})


@pytest.mark.parametrize("rom_id, confirmed", [
    ("pokemon-hns-79ee6df0", True), ("seaglass-3.0-b9f4d332", None), ("emerald-us-f3ae0881", None)])
def test_only_a_rom_with_the_engines_layout_has_its_status2_confirmed_by_it(rom_id, confirmed):
    from pipeline.battle.conditions import status2_confirmed
    from pipeline.rom.profile import load_profile
    p = load_profile(rom_id)
    inferred = any(str(e).startswith("inferred") and "status2" in str(e) for e in p.symbols["gBattleMons"].evidence)
    assert status2_confirmed(p) is (confirmed if confirmed is not None else not inferred)


@pytest.mark.parametrize("hexed, on, used", [
    # nuzmode-test-4 milestone-ko-e000333: Atlas after Defense Curl (e000325) and Rollouts, one of them missed
    ("000000001000000000000000000000000000000000000000000000000000000000000000c000000000000000", {"defense_curl"}, 0b0110),
    # milestone-ko-e000371: Smintheus, Hypnosis (slot 0) and Quick Attack (slot 3) used, nothing on it
    ("0000000000000000000000000000000000000000000000000000000000020000000000002001000000000000", set(), 0b1001),
    # battle-e000354: Atlas as it came in to the next battle: the bits were reset
    ("00" * 44, set(), 0)])
def test_volatiles_of_real_heart_and_soul_saves_decode_to_what_the_log_says(hexed, on, used):
    from pipeline.battle.state import decode_volatile
    from pipeline.rom.layout import load_layout
    from pipeline.rom.profile import load_profile
    spec = load_layout(load_profile("pokemon-hns-79ee6df0")).structs["volatiles"]
    v = decode_volatile(int.from_bytes(bytes.fromhex(hexed), "little"), spec=spec)
    assert len(hexed) == 2 * spec["size"] and v.pop("used_moves") == used and {k for k, x in v.items() if x} == on


@pytest.mark.parametrize("side", ["you", "foe"])
@pytest.mark.parametrize("text", [("rollout", 1), ("", 0), None], ids=["page-unread", "none-read", "unknown"])
def test_the_games_own_rollout_count_is_used_over_the_texts(side, text):
    """1.15.2 rolloutTimer: two landed uses, whatever the pages told: the next one is x4."""
    from pipeline.battle.state import decode_volatile
    from pipeline.rom.layout import load_layout
    from pipeline.rom.profile import load_profile
    spec = load_layout(load_profile("pokemon-hns-79ee6df0")).structs["volatiles"]
    raw = sum(n << 8 * spec[k][0] + spec[k][1] for k, n in (("multipleTurns", 1), ("rolloutTimer", 2)))
    vol = {s: decode_volatile(raw, spec=spec) if s == side else {} for s in ("you", "foe")}
    st = state(bmon(1, moves=(15,), **vol["you"]), bmon(2, moves=(15,), **vol["foe"]))
    st.conditions = Conditions(streak={"you": ("", 0), "foe": ("", 0), side: text})
    row = battle_preview(st, T, FakeCalc())["mine" if side == "you" else "theirs"][0]
    assert row["maxPct"] == 240 and row["power_assumed"].startswith("x4")


@pytest.mark.parametrize("name", ["Rollout", "Ice Ball"])
@pytest.mark.parametrize("side", ["you", "foe"])
def test_ice_ball_follows_rollouts_rule_while_status2_is_not_confirmed(name, side):
    class Named(NotConfirmed):
        def move(self, i):
            m = super().move(i)
            return replace(m, name=name) if m.name == "Rollout" else m
    st = state(bmon(1, moves=(15,)), bmon(2, moves=(15,)))
    st.player.moves[0]["name"] = st.foe.moves[0]["name"] = name
    st.conditions = Conditions(streak={s: (name.lower(), 2) for s in ("you", "foe")})
    row = battle_preview(st, Named(), FakeCalc())["mine" if side == "you" else "theirs"][0]
    assert row["move"] == name and row["maxPct"] == 60 * (1 if side == "you" else 4)      # ours at least, the foe's at most


ROLL = "The opposing SANDSHREW used ROLLOUT!"


@pytest.mark.parametrize("ours, pages, you, foe", [
    ("Atlas", ["Atlas's attack missed!"], 0, 2), ("Atlas", ["Atlas used TACKLE!", "But it failed!"], 0, 2),
    ("Atlas", ["Atlas avoided the attack!"], 0, 0), ("Atlas", ["Atlas protected itself!"], 0, 0),
    ("SANDSHREW", ["SANDSHREW used ROLLOUT!", "SANDSHREW's attack missed!"], 0, 2),
    ("SANDSHREW", ["SANDSHREW used ROLLOUT!", "The opposing SANDSHREW's attack missed!"], 1, 0),
    ("Atlas", ["The opposing SANDSHREW avoided the attack!"], 0, 2),
    ("Atlas", ["But it failed!"], 0, 2)],
    ids=["our-miss", "our-fail", "its-miss", "our-protect", "same-name-ours", "same-name-its", "target-named", "fail-unread"])
def test_a_miss_page_ends_only_the_chain_of_the_side_that_missed(ours, pages, you, foe):
    t = ConditionsTracker(ram_confirmed=False)
    t.set_names(you=ours, foe="SANDSHREW")
    for ln in (ROLL, ROLL, *pages):
        t.feed(ln)
    assert (t.streak["you"][1], t.streak["foe"][1]) == (you, foe)


# -- Fury Cutter: capped at 160; ours is never raised on a count the text may have got wrong --------------------------
SINGLE_MOVES.setdefault(210, Move(210, "Fury Cutter", 6, 0, 40, 95, 20, effect_name="EFFECT_FURY_CUTTER"))


def _fury(side, landed, tables):
    st = state(bmon(1, moves=(210,)), bmon(2, moves=(210,)))
    st.conditions = Conditions(streak={"you": ("", 0), "foe": ("", 0), side: ("fury cutter", landed)})
    return battle_preview(st, tables, PowerCalc())["mine" if side == "you" else "theirs"][0]


@pytest.mark.parametrize("tables", [T, NotConfirmed()], ids=["status2-confirmed", "status2-inferred"])
@pytest.mark.parametrize("landed", [1, 2, 3, 4, 5])
def test_our_fury_cutter_is_shown_at_base_power_after_landed_uses(landed, tables):
    r = _fury("you", landed, tables)
    assert (r["minPct"], r["maxPct"], r["ko"]) == (68, 80, "KO at 40")       # no KO text from a raised power
    assert "least" in r["power_assumed"] and "miss" in r["power_assumed"] and "not have been read" in r["power_assumed"]
    assert r["grows_to"] == 320 and "next_hit" not in r                      # 160 power at the top


@pytest.mark.parametrize("landed, power", [(0, 40), (1, 80), (2, 160), (3, 160), (4, 160), (5, 160)])
def test_a_foes_fury_cutter_rises_with_its_landed_uses_up_to_160(landed, power):
    r = _fury("foe", landed, T)
    assert (r["maxPct"], r["ko"], r["grows_to"]) == (2 * power, f"KO at {power}", 320)
