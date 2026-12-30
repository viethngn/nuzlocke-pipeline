"""The game's own level cap (GameState.game_level_cap): read from its setting, flags and badges; where it is read and not
above the run's cap no exp takes a member past that, so the over-the-cap warnings end there, and only there."""
import dataclasses
import json
from types import SimpleNamespace as NS

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.profile import Symbol
from pipeline.state.reader import CAP_SETTING, read_state
from tests.test_grind import Sim, mon as gmon
from tests.test_nuzlocke_engine import (CANDY_TABLE, Sink, _exp_candy_engine, _seaglass_catch, env, mon,  # noqa: F401
                                        st)
from tests.test_reader import SB1, Fake, make_profile, sym

HNS = json.loads((rom_dir("pokemon-hns-79ee6df0") / "profile.json").read_text())
GAME, BADGES = HNS["mechanics"]["exp_cap"]["game_cap"], HNS["mechanics"]["badge_flags"]
CHAMPION, KANTO = 0x89F, 0x8A0
OFF, EASY, HARD = 0x00, 0x20, 0x40
FLAGS_AT = 0x1000


# -- the reader ----------------------------------------------------------------------------------------------------
def read(byte, *flags, size=304, mechanics=None, setting=True, badge_flags=BADGES):
    """read_state on Heart & Soul's own symbol and caps, with these flags set in the ``size`` flag bytes read."""
    s = HNS["symbols"][CAP_SETTING]
    symbols = {"sb1.flags": sym(FLAGS_AT, size)} if size else {}
    f, bits = Fake(), bytearray(size)
    for n in flags:
        bits[n // 8] |= 1 << n % 8
    f.mem[SB1 + FLAGS_AT] = bytes(bits)
    if setting:         # without the symbol nothing is mapped: Fake refuses such a read
        symbols[CAP_SETTING] = Symbol(addr=int(s["addr"], 16), size=1, mask=int(s["mask"], 16), evidence=["t"])
        f.mem[int(s["addr"], 16)] = bytes([byte])
    mech = {"exp_cap": HNS["mechanics"]["exp_cap"]} if mechanics is None else mechanics
    out = read_state(f, make_profile(symbols=symbols, mechanics={"badge_flags": badge_flags, **mech}))
    assert f.trips <= 2
    return out


def cap_of(*a, **k):
    return read(*a, **k).game_level_cap


@pytest.mark.parametrize("setting, row", [(EASY, [11, 16, 21, 25, 31, 36, 38, 45, 56]),
                                          (HARD, [8, 15, 20, 23, 29, 33, 37, 42, 54])])
def test_the_games_cap_follows_the_badges_and_the_league_flags(setting, row):
    assert [cap_of(setting, *BADGES[:n]) for n in range(9)] == row
    assert cap_of(setting, *BADGES) == row[-1]                           # all 16: the last entry from the 8th on
    assert cap_of(setting, *BADGES[:8], CHAMPION) == 70
    assert cap_of(setting, *BADGES, CHAMPION, KANTO) == cap_of(setting, KANTO) == 100     # the later title first
    assert cap_of(setting | 0x9F, *BADGES[:2]) == row[2]                 # the byte's other bits are other settings


def test_the_games_cap_is_100_while_its_setting_is_off():
    assert cap_of(OFF) == cap_of(OFF, *BADGES[:3], CHAMPION) == cap_of(0x9F) == 100
    assert cap_of(OFF, size=0) == 100                                    # it needs neither the flags nor the badges


def test_the_games_cap_is_none_where_any_part_of_it_is_unread():
    assert cap_of(0x60) is None                                          # a setting with no row
    assert cap_of(EASY, size=0) is None                                  # no flags
    assert cap_of(EASY, size=CHAMPION // 8) is None                      # neither league flag in the bytes read
    assert cap_of(EASY, badge_flags=[*BADGES[:7], 0x2000]) is None       # a badge past the bytes read
    assert cap_of(EASY, CHAMPION, badge_flags=[0x2000]) == 70            # a set flag needs no badges
    assert cap_of(EASY, mechanics={}) is None and cap_of(EASY, mechanics={"exp_cap": {"setting_max": 2}}) is None
    assert cap_of(EASY, setting=False) is None                           # no symbol


def test_the_games_cap_is_dropped_by_a_copy_never_kept_wrong():
    s = read(EASY)
    assert s.game_level_cap == 11 and "game_level_cap" not in dataclasses.asdict(s)
    assert dataclasses.replace(s).game_level_cap is None


@pytest.mark.parametrize("rom", ["emerald-us-f3ae0881", "seaglass-3.0-b9f4d332"])
def test_other_roms_have_no_game_cap(rom):
    path = rom_dir(rom) / "profile.json"
    if not path.is_file():
        pytest.skip("no profile")
    p = json.loads(path.read_text())
    assert CAP_SETTING not in p["symbols"] and "game_cap" not in (p["mechanics"].get("exp_cap") or {})


# -- the engine's warnings (the run's cap is 15 at no badge) -------------------------------------------------------
HOLDS, OPEN = [15, 11], [16, 100, None, "absent"]


def _battle(env, own, exp_short=10):
    """Capped (Lv 15), Near (Lv 14, 10 exp short of 15) and Low against a wild foe, in a ROM of no known cap kind."""
    eng, b = _seaglass_catch(env, 16 ** 3 - exp_short, share_on=True)
    eng._profile["mechanics"] = {"exp_gen": 4, "exp_cap": {"below_cap_boost": False, "game_cap": GAME}}
    near = mon(3, 1, level=14, nick="Near")
    near.exp, near.held_item, near.ot_id, near.friendship = 15 ** 3 - 10, 0, 7, 70
    b.party.append(near)
    return eng, _own_cap(b, own)


def _own_cap(state, own):
    if own != "absent":
        state.game_level_cap = own
    return state


def _cap_words(r):
    return [w for w in r["warnings"] if "level cap" in w or "of the cap" in w]


@pytest.mark.parametrize("fmt", ["single", "double"])
@pytest.mark.parametrize("own", HOLDS + OPEN)
def test_the_battle_warnings_end_only_where_the_games_cap_holds(env, own, fmt):  # noqa: F811
    eng, b = _battle(env, own)
    b.battle_format = fmt
    note, r = eng.exp_cap_note(b, battlers=[1, 3]), eng.after("battle_turn", {}, {}, b, b, [], Sink())
    if own in HOLDS:
        assert note is None and _cap_words(r) == []
        return
    assert [m["name"] for m in note["members"] if m["passes_cap"]] == ["Capped"]
    assert any(w.startswith("Near is within one level of the cap (15)") for w in r["warnings"])
    assert any(w.startswith("a KO or catch next turn could take past the level cap (15): Capped") for w in r["warnings"])
    unknown = own in (None, "absent")           # read above ours: known not to stop there
    assert ("Not known yet" in note["note"]) is unknown and ("not known yet" in str(r["warnings"])) is unknown


@pytest.mark.parametrize("own", HOLDS + OPEN)
def test_the_at_the_cap_warning_ends_only_where_the_games_cap_holds(env, own):  # noqa: F811
    eng, b = _battle(env, own)
    o = _own_cap(st(party=b.party), own)        # out of the battle: no KO note, the member at the cap is named itself
    won = {"id": "e9", "type": "battle_end", "data": {"outcome": "won"}}
    words = _cap_words(eng.after("battle_turn", {}, {}, b, o, [won], Sink()))
    if own in HOLDS:
        assert words == []
        return
    (at,) = [w for w in words if w.startswith("Capped is at the level cap (15): it must not gain a level")]
    assert ("not known yet" in at) is (own in (None, "absent"))


def test_a_member_already_over_the_cap_is_still_named(env):  # noqa: F811
    eng, b = _battle(env, 11)
    b.party[0].level = 16
    r = eng.after("walk_to", {}, {}, st(), _own_cap(st(party=b.party), 11), [], Sink())
    assert r["over_cap"] == ["Capped"] and any(w.startswith("Capped is over the level cap (16 > 15)") for w in r["warnings"])


def test_the_games_cap_read_beats_what_play_showed_and_nothing_is_learned_from_play(env):  # noqa: F811
    eng, b = _battle(env, 100)
    eng._exp_stops[15] = True                   # seen before the setting was turned off
    assert eng.exp_cap_note(b, battlers=[1]) is not None
    b.game_level_cap = None
    assert eng.exp_cap_note(b, battlers=[1]) is None                     # unread: what was seen counts, as before
    for own, notes in ((15, 0), (None, 1)):
        eng, b = _battle(env, own)
        page = {"id": "e8", "type": "turn", "data": {"text": "Capped gained 0 Exp. Points!", "hits": []}}
        s = Sink()
        eng.after("battle_turn", {}, {"reason": "turn"}, b, b, [page], s)
        assert len([c for c in s.of("rule_note") if c[1]["note"] == "exp_stops_at_cap"]) == notes


def test_without_a_run_cap_the_games_cap_adds_nothing(env):  # noqa: F811
    eng, b = _battle(env, 11)
    eng.cap = lambda badges, owned=None: None
    assert eng.exp_cap_note(b) is None and eng.boss_exp(b, b.enemy_party, double=False) is None
    assert _cap_words(eng.after("battle_turn", {}, {}, b, b, [], Sink())) == []


# -- the boss note -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("own", HOLDS + OPEN)
def test_the_boss_note_says_where_the_game_stops_exp(env, own):  # noqa: F811
    eng, b = _battle(env, own)
    r = eng.boss_exp(b, [mon(9, 30, level=15), mon(10, 30, level=15)], double=False)
    rows, note = {m["name"]: m for m in r["members"]}, r["note"]
    assert rows["Capped"]["passes_cap"] is (own not in HOLDS)
    assert rows["Capped"]["exp_to_next"] == 10 and rows["Capped"]["gain_up_to"] > 10       # the bound itself stays
    if own in HOLDS:
        assert f"It takes no one past the cap. The game itself stops exp at Lv. {own}: what is past that is lost." in note
    else:
        assert "It can take past the cap (then it is benched): Capped" in note and "The game itself" not in note
    assert ("Not known yet" in note) is (own in (None, "absent"))


def test_a_game_cap_of_100_is_not_named_where_the_runs_is_100_too(env):  # noqa: F811
    eng, b = _battle(env, 100)
    eng.cap = lambda badges, owned=None: 100
    note = eng.boss_exp(b, b.enemy_party, double=False)["note"]
    assert "takes no one past" in note and "The game itself" not in note


# -- candies -------------------------------------------------------------------------------------------------------
def _candy(env, own, level, item, exp=None, game=GAME, table=CANDY_TABLE, no_cap=False, **args):
    (env[0].parent / "profile.json").unlink(missing_ok=True)       # an earlier call's candy table
    eng = _exp_candy_engine(env, table=table)
    eng._profile.setdefault("mechanics", {})["exp_cap"] = {"game_cap": game} if game else {}
    if no_cap:
        eng.cap, eng.cap_unread = lambda badges, owned=None: None, lambda badges: False
    m = mon(5, 1, level, nick="Eater")
    m.exp = level ** 3 if exp is None else exp
    return eng.check("use_item", {"item": item, "slot": 1, **args}, _own_cap(st(party=[m]), own))


@pytest.mark.parametrize("item", ["Rare Candy", "Exp. Candy XS"])
def test_a_candy_is_refused_at_the_games_cap_and_allowed_under_it(env, item):  # noqa: F811
    for level in (11, 12):
        out = _candy(env, 11, level, item)
        assert out.startswith(f"rule_blocked: Eater (Lv. {level}) is at the game's own level cap (11)")
        assert "the game itself refuses" in out
    assert _candy(env, 11, 10, item) is None and _candy(env, 15, 14, item) is None


def test_an_exp_candy_the_game_cuts_at_its_cap_needs_no_room(env):  # noqa: F811
    assert _candy(env, 15, 14, "Exp. Candy XL", exp=4095 - 720) is None                   # 30000 exp, cut at Lv 15
    assert _candy(env, 15, 14, "Exp. Candy XL", table=None) is None                       # so its size need not be known


@pytest.mark.parametrize("own", OPEN)
def test_candies_are_checked_as_before_where_the_games_cap_does_not_hold(env, own):  # noqa: F811
    assert "over the level cap 15" in _candy(env, own, 14, "Exp. Candy XL")
    assert "over the level cap 15" in _candy(env, own, 15, "Rare Candy")
    assert _candy(env, own, 14, "Rare Candy") is None and _candy(env, own, 14, "Exp. Candy XS") is None
    assert _candy(env, own, 14, "Exp. Candy XS", table=None).startswith("cap_unknown")


def test_candies_are_checked_as_before_where_the_games_cap_is_not_known_to_cover_them(env):  # noqa: F811
    for game in (None, {k: v for k, v in GAME.items() if k != "candies"}):
        assert "over the level cap 15" in _candy(env, 15, 14, "Exp. Candy XL", game=game)


def test_a_candy_without_a_run_cap_or_with_the_override_is_left_to_the_game(env):  # noqa: F811
    assert _candy(env, 11, 12, "Rare Candy", no_cap=True) is None
    assert _candy(env, 11, 12, "Rare Candy", allow_over_cap=True) is None


# -- grind ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("own, reason", [(10, "target_reached"), (9, "target_reached"), (11, "cap_limit"),
                                         (100, "cap_limit"), (None, "cap_limit"), ("absent", "cap_limit")])
def test_grind_stops_for_the_cap_only_where_the_games_does_not_hold(own, reason):
    """71 exp short of Lv 10, the cap; the foe would give far more, and the game cuts it at Lv 10."""
    g = Sim([gmon(1, level=9, exp=900)], foe_level=20)
    fresh = g._state
    g._state = lambda: _own_cap(fresh(), own)
    assert g.grind(move=2, target_level=10, cap=10, max_battles=2)["reason"] == reason


def test_grind_with_the_games_cap_needs_no_exp_table():
    g = Sim([gmon(1, level=9, exp=900)], species={})
    fresh = g._state
    g._state = lambda: NS(**{**vars(fresh()), "game_level_cap": 10})
    assert g.grind(move=2, target_level=10, cap=10, max_battles=1)["reason"] in ("target_reached", "max_battles")
