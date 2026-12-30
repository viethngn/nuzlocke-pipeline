"""Stat stages a script queues before a battle (settotemboost): the finder, the scan's tie to a battle, and what the
tools say. Synthetic ROMs, then the extracted data of the one ROM that has them."""
import json
import struct

import pytest

from pipeline.battle.matchup import boss_matchup
from pipeline.nuzlocke import lookups as L
from pipeline.paths import rom_dir
from pipeline.rom.extract import scan as S
from tests.test_extract_scan import B, EV, a, ctx_for, mi, obj
from tests.test_matchup import R9, FakeCalc, Tables, foe, member

NATIVE = 0x08001001
EXTRACTED = rom_dir("pokemon-hns-79ee6df0") / "extracted"
TRAINERS = [{"id": i, "name": f"T{i}"} for i in (1, 2, 3)]


def call(battler=1, atk=0, deff=0, spe=0, native=NATIVE):
    return b"\x23" + struct.pack("<I", native) + struct.pack("<8H", battler, atk, deff, spe, 0, 0, 0, 0)


def fight(tid):
    return b"\x5c\x00" + struct.pack("<HH", tid, 0) + struct.pack("<II", a(0x200), a(0x200))


WILD = b"\xb6" + struct.pack("<HBHHBH", 150, 70, 0, 151, 70, 0)     # setwildbattle, two species


def branch(at: int) -> bytes:
    """At `at`: goto_if -> OTHER; trainerbattle 1; end; OTHER: trainerbattle 2; end."""
    return b"\x06\x01" + struct.pack("<I", a(at + 6 + 14 + 1)) + fight(1) + b"\x02" + fight(2) + b"\x02"


def scanned(scripts: list[bytes], count=None, native=True, at=None):
    """(trainers by id, static_mon events, ctx) of a map with one object per script."""
    b = B()
    at = at or [0x300 + 0x200 * i for i in range(len(scripts))]
    for off, code in zip(at, scripts):
        b.put(off, code)
    b.events(objs=[obj(i + 1, i + 1, 1, off) for i, off in enumerate(at)])
    ctx = ctx_for(b, [mi(events=EV)], trainers=TRAINERS)
    if native:
        n = sum(s.count(b"\x23" + struct.pack("<I", NATIVE)) for s in scripts)
        ctx.profile.rom_tables["stat_boost_native"] = {"addr": NATIVE, "count": n if count is None else count}
    events = S.scan(ctx)
    return ({t["id"]: t for t in ctx.data["trainers"]}, [e for e in events if e["type"] == "static_mon"], ctx)


# -- the finder ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("find", [S.find_stat_boost_native, S.find_wild_moves_native])
def test_a_rom_without_the_command_gives_no_entry(find):
    assert find(B().rom()) is None


def rom_with(*calls):
    b = B()
    for i, c in enumerate(calls):
        b.put(0x300 + 0x40 * i, c)
    return b.rom()


def test_the_finder_wants_five_calls_all_of_the_shape_and_one_native():
    good = [call(spe=1)] * 5
    assert S.find_stat_boost_native(rom_with(*good))["count"] == 5
    assert S.find_stat_boost_native(rom_with(*good[:4])) is None
    for odd in (call(battler=4, spe=1), call(spe=7), call()):    # one call that is not the shape
        assert S.find_stat_boost_native(rom_with(*good, odd)) is None
    assert S.find_stat_boost_native(rom_with(*good, *[call(atk=1, native=NATIVE + 0x100)] * 5)) is None


@pytest.mark.parametrize("odd", [call(spe=0x8001), call(battler=0x8001, spe=1), call(spe=0xFFFF)])
def test_a_variable_or_negative_call_is_accepted_and_reaches_its_trainer_as_unknown(odd):
    scripts = [call(spe=1) + fight(1) + b"\x02"] * 5 + [odd + fight(2) + b"\x02"]
    found = S.find_stat_boost_native(rom_with(*scripts))
    assert (found["addr"], found["count"]) == (NATIVE, 6)
    t, _, _ = scanned(scripts, count=found["count"])
    assert t[2]["start_boosts"] is None and t[1]["start_boosts"] == [{"battler": 1, "boosts": {"spe": 1}}]
    assert L.boost_lines(["A"], {**t[2], "party": [{}]}) == ["A", "starting stat boosts unknown"]


def test_the_wild_moves_finder():
    one = b"\x23" + struct.pack("<I", NATIVE) + struct.pack("<HBH4H", 9, 50, 0, 1, 2, 3, 4) + bytes(13)
    assert S.find_wild_moves_native(rom_with(*[one] * 5))["count"] == 5
    assert S.find_stat_boost_native(rom_with(*[one] * 5)) is None


# -- the scan --------------------------------------------------------------------------------------------------------

def test_a_boost_goes_to_the_battle_its_straight_line_starts():
    t, _, _ = scanned([call(spe=2) + fight(1) + b"\x02", fight(2) + b"\x02"])
    assert t[1]["start_boosts"] == [{"battler": 1, "boosts": {"spe": 2}}]
    assert t[2]["start_boosts"] == [] and t[3]["start_boosts"] == []        # 3: no script, every call was reached


def test_a_call_the_scan_missed_leaves_unseen_trainers_unknown():
    t, _, _ = scanned([fight(2) + b"\x02"], count=5)
    assert t[2]["start_boosts"] == [] and t[3]["start_boosts"] is None


def test_a_rom_without_the_native_gives_no_field():
    t, st, _ = scanned([fight(1) + b"\x02", WILD + b"\xb7\x02"], native=False)
    assert all("start_boosts" not in x for x in [*t.values(), *st])


def test_a_stage_or_battler_from_a_variable_is_unknown():
    for code in (call(spe=0x8001), call(battler=0x8001, spe=1)):
        t, _, _ = scanned([code + fight(1) + b"\x02"])
        assert t[1]["start_boosts"] is None


def test_a_boost_no_battle_takes_is_unknown_for_that_script():
    t, _, _ = scanned([call(spe=1) + b"\x02"])
    assert t[1]["start_boosts"] == []                   # another script's trainer: no script starts it
    # boost on one branch, the battle after the join: the line cannot be followed past the join
    join = b"\x06\x01" + struct.pack("<I", a(0x300 + 6 + 21)) + call(spe=1) + fight(1) + b"\x02"
    t, _, _ = scanned([join])
    assert t[1]["start_boosts"] is None


def test_two_scripts_that_disagree_about_a_trainer_are_unknown():
    t, _, _ = scanned([call(spe=1) + fight(1) + b"\x02", fight(1) + b"\x02"])
    assert t[1]["start_boosts"] is None


def test_a_double_keeps_each_battler():
    t, _, _ = scanned([call(1, spe=1) + call(3, atk=2) + fight(1) + b"\x02"])
    assert t[1]["start_boosts"] == [{"battler": 1, "boosts": {"spe": 1}}, {"battler": 3, "boosts": {"atk": 2}}]


def test_a_scripted_wild_battle_carries_its_boost():
    _, st, _ = scanned([WILD + call(3, deff=1) + b"\xb7\x02", WILD + b"\xb7\x02"])
    assert [e.get("start_boosts") for e in st] == [[{"battler": 3, "boosts": {"def": 1}}], None]


def test_a_battle_on_the_other_branch_after_a_boost_is_not_said_to_be_unboosted():
    # settotemboost; goto_if -> OTHER; trainerbattle 1; end; OTHER: trainerbattle 2
    t, _, _ = scanned([call(spe=1) + branch(0x300 + 21)])
    assert t[2]["start_boosts"] is None and t[1]["start_boosts"] == [{"battler": 1, "boosts": {"spe": 1}}]


@pytest.mark.xfail(strict=True, reason="defect: a goto_if after a waitstate on the way is not counted as a fork")
def test_a_branch_after_a_waitstate_on_the_way_is_not_said_to_be_unboosted():
    t, _, _ = scanned([call(spe=1) + b"\x27" + branch(0x300 + 22)])
    assert t[2]["start_boosts"] != []


# -- what the tools say ----------------------------------------------------------------------------------------------

def trainer(n, **kw):
    return {"party": [{"species": i} for i in range(n)], **kw}


UP = {"battler": 1, "boosts": {"spe": 2, "spa": 1}}


def test_words_for_one_several_none_unknown_and_not_extracted():
    assert L.boost_lines(["A"], trainer(1, start_boosts=[UP])) == ["A (starts with Speed +2, Sp. Atk +1)"]
    two = L.boost_lines(["A", "B"], trainer(2, start_boosts=[UP]))
    assert two[:2] == ["A", "B"] and "first foe sent out" in two[2] and "not in the data" in two[2]
    assert L.starting_boosts(trainer(2, start_boosts=[UP]))[0] == [None, None]
    assert L.starting_boosts(trainer(1, start_boosts=[])) == ([{}], "none")
    assert L.boost_lines(["A"], trainer(1, start_boosts=[])) == ["A"]
    assert L.starting_boosts(trainer(1, start_boosts=None))[1].startswith("unknown")
    assert L.boost_lines(["A"], trainer(1, start_boosts=None)) == ["A", "starting stat boosts unknown"]
    for tr in (trainer(1), None):
        assert L.starting_boosts(tr)[1].startswith("not extracted")
        assert L.boost_lines(["A"], tr) == ["A"]


@pytest.mark.parametrize("battler", [0, 2])
def test_a_boost_of_our_side_is_not_told_as_the_foes(battler):
    rows = [{"battler": battler, "boosts": {"spe": 1}}]
    assert "foe sent out" not in L.starting_boosts(trainer(1, start_boosts=rows))[1]
    assert "wild Pokémon" not in L._static_boosts(rows)


def test_a_boosted_foes_numbers_count_the_stages():
    plain = foe("Makuhita", ["Tackle"], ability="Thick Fat", nature="Hardy")    # speed 18, ours 30
    up = {**plain, "starting_boosts": {"spe": 2}}
    rows = [boss_matchup({"team": [t]}, [member(51, "Tern", [12])], Tables(), FakeCalc(), R9)[0]
            for t in (plain, up)]
    assert [r["vs"][0]["faster"] for r in rows] == ["you", "foe"]
    assert "starting_boosts" not in rows[0] and rows[1]["starting_boosts"] == {"spe": 2}


@pytest.mark.parametrize("said, rows, noted", [
    ("the first foe sent out starts with Speed +1 (which Pokémon that is, is not in the data)", [{}, {}], True),
    ("unknown: a foe may start with raised stats", [{}], True),
    ("the first foe sent out starts with Speed +1", [{"starting_boosts": {"spe": 1}}], False),
    ("none", [{}], False),
    ("not extracted for this ROM: a foe may start with raised stats", [{}], False)])
def test_vs_party_says_when_its_numbers_leave_the_boosts_out(monkeypatch, said, rows, noted):
    from types import SimpleNamespace as NS

    from pipeline import mcp_server
    from tests.test_mcp_tools import _vs_party_env
    _vs_party_env(monkeypatch, NS(party=[]), None)
    view = {"id": "x", "starting_boosts": said, "team": [{"species_id": 7, "level": 30, **r} for r in rows]}
    monkeypatch.setattr(mcp_server, "_lookup", lambda fn, **kw: dict(view))
    assert ("matchup_note" in mcp_server.boss_info("x", vs_party=True)) is noted


def test_a_vanilla_engine_without_the_field_says_none():
    assert L.starting_boosts(trainer(1), vanilla=True) == ([{}], "none")


# -- the extracted data ----------------------------------------------------------------------------------------------

needs_data = pytest.mark.skipif(not (EXTRACTED / "trainers.json").exists(), reason="Heart & Soul data not present")


@needs_data
def test_the_extracted_trainers_and_bosses():
    ex = L.Extracted(EXTRACTED)
    trainers = {t["id"]: t for t in json.loads((EXTRACTED / "trainers.json").read_text())}
    assert sorted(i for i, t in trainers.items() if t.get("start_boosts") != []) == [384, 385, 386, 387, 388, 609, 610, 611]
    assert {b.get("kind") for b in ex.bosses} >= {"elite_four", "champion", "rival"}
    assert [b["id"] for b in ex.bosses if trainers[b["trainer"]]["start_boosts"] != []] == []


@needs_data
def test_the_extracted_wild_battles_with_moves():
    ex = L.Extracted(EXTRACTED)
    up = {(s["species_name"], s["level"]) for area in ex.areas for s in L.area_info(ex, area=area)["statics"]
          if s.get("starting_boosts")}
    assert up >= {("Sneasler", 80), ("Arcanine-H", 80), ("Ursaluna", 80), ("Overqwil", 80), ("Wyrdeer", 80),
                  ("Kleavor", 80), ("Electrode-H", 80), ("Typhlosion-H", 80), ("Arceus", 100)}
    assert len(up) == 16


@needs_data
@pytest.mark.parametrize("name, line", [
    ("zuki-386", "Umbreon Lv48 (starts with Speed +1, Sp. Atk +2)"),
    ("miki-388", "Flareon Lv48 (starts with Sp. Atk +1, Sp. Def +2)"),
    ("kuni-387", "Vaporeon Lv48 (starts with Defense +2, Sp. Def +1)")])
def test_the_real_kimono_girls(name, line):
    ex = L.Extracted(EXTRACTED)
    tr = L._trainer_row(ex, int(name.split("-")[1]))
    assert L.boost_lines([f"{p['species_name']} Lv{p['level']}" for p in tr["party"]], tr) == [line]
    view = L.boss_info(ex, name_or_id=name)
    assert view["team"][0]["starting_boosts"] == tr["start_boosts"][0]["boosts"]
    assert view["starting_boosts"].startswith("the first foe sent out starts with")
