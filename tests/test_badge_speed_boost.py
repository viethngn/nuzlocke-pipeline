"""The Gen 3 Speed badge boost decides who goes first (Heart & Soul). Expected values come from the game source, not
from the pipeline: hns src/battle_main.c:4935 GetBattlerTotalSpeedStat, src/battle_util.c:9135-9157 GetBadgeBoostModifier
and ShouldGetStatBadgeBoost, include/fpmath.h:70, include/config/battle.h (badge 3, B_PARALYSIS_SPEED GEN_3)."""
import struct
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline.battle import actor as A
from pipeline.battle import doubles as D
from pipeline.battle.matchup import boss_matchup
from pipeline.battle.mechanics import SPEED_BOOST_UNREAD, effective_speed, rules_for, speed_rules
from pipeline.battle.preview import battle_preview
from pipeline.battle.state import BattleState
from pipeline.calc.service import CalcService
from pipeline.rom.profile import load_profile
from pipeline.rom.tables import Move
from tests import test_matchup as tm
from tests import test_preview as tp
from tests import test_preview_doubles as td

HNS_ID = "pokemon-hns-79ee6df0"
RULES = rules_for(load_profile(HNS_ID))
BADGE = 3


def game_speed(raw, *, stage=0, boosted=False, item=None, tailwind=False, par=False, double=False, quick_feet=False):
    """GetBattlerTotalSpeedStat in the game's integers (`double`: a weather ability's x2)."""
    up, down = (10 + 5 * stage, 10) if stage >= 0 else (10, 10 - 5 * stage)
    s = raw * up // down
    if double:
        s *= 2
    if quick_feet:
        s = s * 150 // 100
    if boosted:
        s = (4506 * s + 2047) >> 12
    if item == "Iron Ball":
        s //= 2
    elif item == "Choice Scarf":
        s = s * 150 // 100
    if tailwind:
        s *= 2
    if par and not quick_feet:
        s //= 4
    return s


def first(you, foe, trick_room=False):
    return "tie" if you == foe else "you first" if (you > foe) != trick_room else "foe first"


def show(you, foe, badges, rules=RULES, moves=(1,), foe_moves=(9,), field=None, **kw):
    """battle_preview of our Pokemon at Speed `you` against a foe at `foe` (or given battlers)."""
    you = tp.bmon(1, moves=moves, spe=you) if isinstance(you, int) else you
    foe = tp.bmon(3, moves=foe_moves, spe=foe, ability="") if isinstance(foe, int) else foe
    st = BattleState(True, you, foe, field or tp.fld(), badges=badges)
    return battle_preview(st, tp.T, kw.pop("calc", None) or tp.FakeCalc(), rules=rules, **kw)


def unsure(out):
    return SPEED_BOOST_UNREAD in out["order"]["uncertain"]


# -- singles ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("you,foe", [(80, 82), (67, 68)], ids=["Houndoom-Mamoswine", "Ponyta-Jynx"])
def test_the_two_live_cases(you, foe):
    for badges, want, chance in (([1, 2, 3], "you first", 1), ([BADGE], "you first", 1), ([], "foe first", 0),
                                 ([1, 2, 4, 7], "foe first", 0)):
        out = show(you, foe, badges)
        assert out["speed"] == want and out["order"]["first"] == want.split()[0], badges
        assert out["mine"][0]["goes_first"] == chance and out["theirs"][0]["goes_first"] == 1 - chance
        assert not unsure(out)


def test_a_tie_is_made_and_broken_by_the_boost():
    out = show(80, 88, [BADGE])                 # 80 -> 88
    assert out["speed"] == "tie" and out["order"]["first"] == "tie" and out["mine"][0]["goes_first"] == 0.5
    assert show(80, 80, [BADGE])["speed"] == "you first"
    assert show(80, 80, [])["speed"] == "tie"


def test_the_foe_never_gets_it():
    assert show(88, 80, [BADGE])["speed"] == "you first"
    assert show(84, 80, [])["speed"] == "you first"         # a boosted foe (88) would be first
    r, _ = speed_rules(RULES, [BADGE], {})
    assert effective_speed(tp.bmon(3, spe=80), "foe", {}, r) == 80
    assert effective_speed(tp.bmon(3, spe=80), "you", {}, r) == 88


@pytest.mark.parametrize("you,foe,flips", [(80, 82, True), (80, 80, True), (80, 88, True), (80, 89, False),
                                           (80, 79, False)])
def test_unread_badges_are_uncertain_only_when_the_boost_changes_the_order(you, foe, flips):
    out = show(you, foe, None)
    assert unsure(out) is flips
    assert out["speed"] == first(you, foe)                  # the worse for us: no boost


def test_unread_badges_in_trick_room_show_the_boosted_speed():
    """Slower first: the boost is the worse case there."""
    room = tp.fld(trick_room=3)
    out = show(80, 82, None, field=room)
    assert out["speed"] == "foe first" and unsure(out)
    assert show(80, 82, [], field=room)["speed"] == "you first"
    assert show(80, 82, [BADGE], field=room)["speed"] == "foe first"
    assert not unsure(show(80, 79, None, field=room))


def test_the_switch_in_rows_count_the_boost():
    bench = [(1, tm.member(3, "Newt", [1], spe=80))]
    for badges, foe_first in (([BADGE], 0), ([], 1), (None, 1)):
        out = show(10, 82, badges, bench=bench)
        assert out["switch_ins"][0]["theirs"][0]["goes_first"] == foe_first, badges


# -- rounding and the order of the modifiers ----------------------------------------------------------------------------

def tool_speed(raw, field=None, **m):
    f = field or tp.fld(weather="rain" if m.get("double") else None,
                        side={"you": {"tailwind": 3} if m.get("tailwind") else {}, "foe": {}})
    ab = "Quick Feet" if m.get("quick_feet") else "Swift Swim" if m.get("double") else ""
    mon = tp.bmon(3, spe=raw, item=m.get("item"), status="par" if m.get("par") else None, ability=ab,
                  boosts={"spe": m.get("stage", 0)})
    r, unread = speed_rules(RULES, [BADGE] if m.get("boosted") else [], f)
    assert unread is False
    return effective_speed(mon, "you", f, r)


def test_the_boost_rounds_as_the_game_does():
    assert [tool_speed(n, boosted=True) for n in (5, 14, 15, 25, 45, 67, 80)] == [6, 15, 17, 28, 50, 74, 88]
    for n in range(1, 700):
        assert tool_speed(n, boosted=True) == game_speed(n, boosted=True), n


@pytest.mark.parametrize("raw,mods", [
    (81, {"stage": 1}),                             # 121 -> 133
    (100, {"stage": -1}),                           # 66 -> 73
    (45, {"item": "Iron Ball"}),                    # 50 -> 25; the item first: 22 -> 24
    (80, {"item": "Choice Scarf"}),                 # 88 -> 132
    (45, {"tailwind": True}),                       # 50 -> 100; Tailwind first: 90 -> 99
    (80, {"par": True}),                            # 88 -> 22
    (76, {"par": True}),                            # 84 -> 21
    (45, {"double": True}),                         # 90 -> 99; the boost first: 50 -> 100
    (80, {"quick_feet": True, "par": True}),        # 120 -> 132
    (80, {"par": True, "tailwind": True, "item": "Choice Scarf"}),
], ids=str)
def test_the_boost_sits_between_the_abilities_and_the_item(raw, mods):
    assert tool_speed(raw, boosted=True, **mods) == game_speed(raw, boosted=True, **mods)


@pytest.mark.parametrize("raw,mods,foe", [
    (61, {"item": "Choice Scarf"}, 100),            # 67 -> 100, not 100.5
    (81, {"par": True}, 22),                        # 89 -> 22, not 22.25
    (61, {"item": "Iron Ball"}, 33),                # 67 -> 33, not 33.5
], ids=str)
def test_a_fraction_the_game_drops_is_a_tie(raw, mods, foe):
    assert game_speed(raw, boosted=True, **mods) == foe
    you = tp.bmon(3, moves=(1,), spe=raw, item=mods.get("item"), status="par" if mods.get("par") else None, ability="")
    assert show(you, foe, [BADGE])["speed"] == "tie"


# -- which battles ------------------------------------------------------------------------------------------------------

# include/constants/battle.h: link, Battle Tower, e-Reader, Dome, Palace, Arena, Factory, Pike, Pyramid, recorded link,
# secret base
NO_BOOST_BITS = {1, 8, 11, 16, 17, 18, 19, 20, 21, 25, 27}
FLAGS_AT = 0x020000AC


def reads(monkeypatch, bits, owned=(1, 2, 3)):
    """An actor stand-in on a RAM whose gBattleTypeFlags has `bits` (None: the read fails)."""
    def read(addr, n):
        assert (addr, n) == (FLAGS_AT, 4)
        if bits is None:
            raise OSError("no RAM")
        return struct.pack("<I", sum(1 << b for b in bits))
    monkeypatch.setattr(A, "read_badges", lambda c, p: None if owned is None else list(owned))
    act = NS(client=NS(read=read), profile=load_profile(HNS_ID))
    act._boost_badges = lambda: A.BattleActor._boost_badges(act)
    return act


@pytest.mark.parametrize("bit", range(32))
def test_the_battle_types_with_no_boost(monkeypatch, bit):
    got = reads(monkeypatch, {3, bit})._boost_badges()
    assert got == ([] if bit in NO_BOOST_BITS else [1, 2, 3])


def test_unreadable_flags_or_badges_are_unread(monkeypatch):
    assert reads(monkeypatch, None)._boost_badges() is None
    assert reads(monkeypatch, {3}, owned=None)._boost_badges() is None
    assert reads(monkeypatch, {3, 8}, owned=None)._boost_badges() == []      # no boost there, whatever is owned


class Seen(Exception):
    pass


@pytest.mark.parametrize("bits,want", [({3}, [1, 2, 3]), ({3, 27}, []), (None, None)])
def test_the_actor_hands_both_previews_the_badges(monkeypatch, bits, want):
    got = []

    def catch(st, *a, **k):
        got.append(st.badges)
        raise Seen
    monkeypatch.setattr(A, "battle_preview", catch)
    monkeypatch.setattr(D, "doubles_preview", catch)
    act = reads(monkeypatch, bits)
    for k, v in dict(_party_facts=lambda bm: (bm, None), run_ledger=None, tables=None, calc=None, catch_refusal=None,
                     _bench=lambda k: [], _balls=lambda st: [], _run_tries=0, _set_format=lambda f: None,
                     _party_moves=lambda fs: fs, _screens=lambda: set(), _field_bench=lambda fs: [],
                     _partner_slots=lambda fs: set()).items():
        setattr(act, k, v)
    with pytest.raises(Seen):
        A.BattleActor._preview_of(act, tp.state(tp.bmon(1), tp.bmon(3)))
    with pytest.raises(Seen):
        A.BattleActor._doubles_preview_of(act, td.field_state(), NS(phase="action_menu"))
    assert got == [want, want]


# -- double battles -----------------------------------------------------------------------------------------------------

class StatCalc(tp.FakeCalc):
    """FakeCalc with the attacker's Attack stat_mods applied."""
    def calc(self, a, d, m, field=None):
        k = (a.get("stat_mods") or {}).get("spa" if m["overrides"]["category"] == "Special" else "atk", 4096) / 4096
        r = super().calc(a, d, m, field)
        return {**r, "minPct": r["minPct"] * k, "maxPct": r["maxPct"] * k}


def four(badges, spe=(80, 82, 67, 68), fmt="double", field=None):
    m = [td.mon(n, spe=s) for n, s in zip(("Houndoom", "Mamo", "Ponyta", "Jynx"), spe)]
    fs = replace(td.field_state(*m, fmt=fmt), badges=badges)
    if field:
        fs = replace(fs, field=field)
    return td.doubles_preview(fs, td.TB, StatCalc(), rules=RULES, screens={"picker", "show_targets", "show_field"})


def order(out):
    return [(o["name"], o["speed"]) for o in out["order"]]


def test_doubles_order_with_and_without_the_badge():
    assert order(four([BADGE])) == [("Houndoom", 88), ("Mamo", 82), ("Ponyta", 74), ("Jynx", 68)]
    assert order(four([])) == [("Mamo", 82), ("Houndoom", 80), ("Jynx", 68), ("Ponyta", 67)]
    tied = four([BADGE], spe=(80, 88, 10, 9))["order"]
    assert [o.get("tie") for o in tied] == [True, True, None, None]


def test_doubles_unread_badges():
    out = four(None)
    assert order(out)[0] == ("Mamo", 82) and SPEED_BOOST_UNREAD in out["notes"]
    assert SPEED_BOOST_UNREAD not in four(None, spe=(80, 200, 67, 10))["notes"]
    assert SPEED_BOOST_UNREAD not in four([])["notes"] + four([BADGE])["notes"]
    room = four(None, field=td.fld(trick_room=3))
    assert order(room) == [("Jynx", 68), ("Ponyta", 74), ("Mamo", 82), ("Houndoom", 88)]
    assert SPEED_BOOST_UNREAD in room["notes"]


def test_a_partner_s_pokemon_gets_the_player_s_boost():
    """ShouldGetStatBadgeBoost asks only IsOnPlayerSide(battler) and the player's own badge flag, and neither it nor the
    speed function looks at BATTLE_TYPE_INGAME_PARTNER: battler 2 is boosted beside an NPC partner too."""
    out = four([1, BADGE], fmt="partner")
    assert order(out) == [("Houndoom", 88), ("Mamo", 82), ("Ponyta", 74), ("Jynx", 68)]
    hit = out["partner"]["moves"][0]["vs"]["foe_left"]["maxPct"]
    assert hit == pytest.approx(80 * 4506 / 4096)
    assert order(four([], fmt="partner"))[-1] == ("Ponyta", 67)


@pytest.mark.parametrize("badge,special", [(1, False), (7, True)])
def test_doubles_attack_and_special_attack_boosts(monkeypatch, badge, special):
    if special:
        swift = Move(1, "Swift", 1, 1, 40, 100, 35, effect_name="EFFECT_HIT", target=td.T["selected"])
        monkeypatch.setitem(td.MOVES, 1, swift)
        raw = [{"id": 1, "name": "Swift", "pp": 10, "type": "Normal", "category": "Special", "power": 40, "accuracy": 100}]
        plain_mon = tp.bmon(3, ability="")
        monkeypatch.setattr(td, "mon", lambda n, spe: replace(plain_mon, nickname=n, moves=raw,
                                                              stats={**plain_mon.stats, "spe": spe}))
    plain, up, other = four([]), four([badge]), four([8 - badge])
    for pos in ("left", "right"):
        def pct(out, key):
            return out["mine"][pos][0]["vs"][key]["maxPct"]
        for key in ("foe_left", "foe_right", "ally"):       # a hit on our own ally is raised too
            assert pct(plain, key) == pct(other, key) == 80
            assert pct(up, key) == pytest.approx(80 * 4506 / 4096)
    for foe in ("foe_left", "foe_right"):                   # the foes' hits are not
        assert {r["maxPct"] for r in up["theirs"][foe][0]["vs"].values()} == {80}
    bound = four(None)["mine"]["left"][0]["vs"]["foe_left"]
    assert bound["maxPct"] == 80 and bound["could_be_up_to"] == pytest.approx(80 * 4506 / 4096, abs=0.1)


# -- ROMs without the config --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rom", ["seaglass-3.0-b9f4d332", "emerald-us-f3ae0881"])
def test_a_rom_without_the_config_is_unchanged(rom):
    rules = rules_for(load_profile(rom))
    assert "badge_boost" not in rules
    outs = [show(80, 82, b, rules=rules) for b in ([1, 2, 3], [], None)]
    assert outs[0] == outs[1] == outs[2]
    assert outs[0]["speed"] == "foe first" and not unsure(outs[0])
    assert not any("adge" in n for n in outs[0].get("notes") or [])


# -- boss_matchup -------------------------------------------------------------------------------------------------------

def test_boss_matchup_with_badges_given_unread_and_not_owned():
    boss = {"team": [tm.foe("Makuhita", ["Tackle"], ability="Thick Fat")]}      # Speed 18 at its fastest nature

    def vs(spe, **kw):
        return boss_matchup(boss, [tm.member(51, "Tern", [12], spe=spe)], tm.Tables(), tp.FakeCalc(), RULES,
                            **kw)[0]["vs"][0]
    tied = next(s for s in range(5, 60) if vs(s, badges=[])["faster"] == "tie")
    under = tied - 1                                # one below the foe: the boost puts it ahead
    assert game_speed(under, boosted=True) > tied
    got = {k: vs(under, badges=b) for k, b in (("owned", [1, 2, 3]), ("none", []), ("unread", None))}
    assert {k: v["faster"] for k, v in got.items()} == {"owned": "you", "none": "foe", "unread": "foe"}
    assert [k for k, v in got.items() if "faster_uncertain" in v] == ["unread"]
    assert got["owned"]["foe_best"]["goes_first"] == 0 and got["none"]["foe_best"]["goes_first"] == 1
    assert vs(under) == got["unread"]                                   # left out: unread
    assert "faster_uncertain" not in vs(5) and "faster_uncertain" not in vs(59)


# -- Gyro Ball / Electro Ball: power from the same Speeds (src/battle_util.c:6454-6474) ----------------------------------

@pytest.fixture(scope="module")
def calc():
    s = CalcService()
    yield s
    s.close()


BALLS = {101: Move(101, "Gyro Ball", 9, 0, 1, 100, 5, effect_name="EFFECT_GYRO_BALL"),
         102: Move(102, "Electro Ball", 14, 1, 1, 100, 10, effect_name="EFFECT_ELECTRO_BALL")}


def ball(monkeypatch, calc, side, move, badges):
    """The row of `side`'s Gyro or Electro Ball, both Pokemon at their own calculated stats."""
    for i, m in BALLS.items():
        monkeypatch.setitem(tp.MOVES, i, m)
    stats = {k: v for k, v in tp.calc_stats(tp.SPECIES[3].base, 50, {k: 31 for k in tp.STAT_KEYS},
                                            {k: 0 for k in tp.STAT_KEYS}, "Hardy").items()}
    mons = [replace(tp.bmon(3, moves=(move if s == side else 1,), level=50, ability=""), hp=stats["hp"], max_hp=stats["hp"],
                    stats={k: v for k, v in stats.items() if k != "hp"}) for s in ("you", "foe")]
    out = show(*mons, badges, calc=calc)
    return out["mine" if side == "you" else "theirs"][0]


def test_our_boosted_speed_changes_the_balls_power(monkeypatch, calc):
    """Equal Speeds: Gyro Ball 25 * 1 + 1 = 26, ours boosted 23, against our boosted Speed 28; Electro Ball 60 at ratio
    1, the foe's falls to 40 against our boosted Speed."""
    def top(side, move, badges):
        return ball(monkeypatch, calc, side, move, badges)["maxPct"]
    assert top("you", 101, [BADGE]) < top("you", 101, [])
    assert top("foe", 101, [BADGE]) > top("foe", 101, [])
    assert top("foe", 102, [BADGE]) < top("foe", 102, [])
    assert top("you", 102, [BADGE]) == top("you", 102, [])      # 1.1 is still ratio 1


def test_unread_badges_never_understate_the_foe_s_gyro_ball(monkeypatch, calc):
    """Our boost makes its Gyro Ball stronger: with the badge unread, the row's upper number must reach that."""
    owned = ball(monkeypatch, calc, "foe", 101, [BADGE])
    unread = ball(monkeypatch, calc, "foe", 101, None)
    assert max(unread["maxPct"], unread.get("could_be_up_to", 0)) >= owned["maxPct"]
