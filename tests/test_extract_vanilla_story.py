"""M6 Task 7b: bosses.json, segments and areas.json of vanilla Emerald, on a temp copy of the rom dir after a full
`run_extract` (the `ex_run` fixture of test_extract_vanilla_scan.py: nothing is written into roms/emerald-us-f3ae0881).

Expected values are pret/pokeemerald @ acea1ac (.scratch/pret/pokeemerald), parsed from its source, not hardcoded:
include/constants/opponents.h (trainer ids), src/data/trainers.h (`.party = ...(sParty_X)`) and
src/data/trainer_parties.h (`.lvl = N` of each party).
"""
import json
import re

import pytest

from pipeline.paths import rom_dir
from tests.test_extract_vanilla_scan import EMERALD, PRET, ROM_FILES, ex_run, needs_pret  # noqa: F401 (ex_run: fixture)

pytestmark = pytest.mark.skipif(not ROM_FILES, reason="Emerald ROM not present")
SEAGLASS_BOSSES = rom_dir("seaglass-3.0-b9f4d332") / "extracted" / "bosses.json"

# segment id -> (boss name, level cap): the vanilla Gen 3 caps (each = the highest level on the boss's team)
CAPS = {"badge-1": ("Roxanne", 15), "badge-2": ("Brawly", 19), "badge-3": ("Wattson", 24), "badge-4": ("Flannery", 29),
        "badge-5": ("Norman", 31), "badge-6": ("Winona", 33), "badge-7": ("Tate&Liza", 42), "badge-8": ("Juan", 46),
        "elite-four-1": ("Sidney", 49), "elite-four-2": ("Phoebe", 51), "elite-four-3": ("Glacia", 53),
        "elite-four-4": ("Drake", 55), "champion": ("Wallace", 58)}


def _ids() -> dict[str, int]:
    """pret include/constants/opponents.h: `#define TRAINER_X 123`."""
    return {m[1]: int(m[2]) for m in re.finditer(r"#define (TRAINER_\w+)\s+(\d+)\b",
                                                  (PRET / "include/constants/opponents.h").read_text())}


def _party_max(trainer: str) -> int:
    """The highest `.lvl` of the party of pret `trainer` (a TRAINER_ constant)."""
    trainers = (PRET / "src/data/trainers.h").read_text()
    party = re.search(rf"\[{trainer}\] =\s*\{{.*?\.party = \w+\((\w+)\)", trainers, re.S)[1]
    parties = (PRET / "src/data/trainer_parties.h").read_text()
    body = re.search(rf"\b{party}\[\] = \{{(.*?)\n\}};", parties, re.S)[1]
    return max(int(n) for n in re.findall(r"\.lvl = (\d+)", body))


def _id_name(ids: dict[str, int], i: int) -> str:
    return next(n for n, v in ids.items() if v == i)


# -- segments and caps ----------------------------------------------------------------------------

@needs_pret
def test_segment_caps_are_each_the_highest_level_on_the_boss_team_in_pret(ex_run):
    b = ex_run.read("bosses")
    by_id = {x["id"]: x for x in b["bosses"]}
    assert [s["id"] for s in b["segments"]] == list(CAPS)           # 8 badges, 4 Elite Four, the Champion, in order
    ids = _ids()
    for s in b["segments"]:
        name, cap = CAPS[s["id"]]
        boss = by_id[s["boss"]]
        pret = _party_max(_id_name(ids, boss["trainer"]))           # trainers.h / trainer_parties.h
        assert (boss["name"], s["cap"], boss["cap"], pret) == (name, cap, cap, cap), s["id"]
    assert [s["index"] for s in b["segments"]] == list(range(13)) and b["gym_order_complete"] is True


def test_segment_shape_equals_seaglass(ex_run):
    segs = ex_run.read("bosses")["segments"]
    assert len(segs) == 8 + 4 + 1                                   # badges + E4 members + Champion
    assert [s["kind"] for s in segs] == ["badge"] * 8 + ["elite_four"] * 4 + ["champion"]
    assert [s["badge"] for s in segs[:8]] == list(range(1, 9))
    if SEAGLASS_BOSSES.exists():
        sg = json.loads(SEAGLASS_BOSSES.read_text())["segments"]
        assert [(s["id"], s["kind"], s["cap"]) for s in segs] == [(s["id"], s["kind"], s["cap"]) for s in sg]


def test_the_caps_check_is_recorded_and_passes(ex_run):
    hits = [(n, ok, d) for n, ok, d in ex_run.report.checks if n.startswith("caps vs ROM")]
    assert [(n, ok) for n, ok, _d in hits] == [("caps vs ROM trainer data (no level-cap table in vanilla)", True)]
    assert "each segment's cap equals its boss's highest level in trainers.json" in hits[0][2]
    assert "champion 58" in hits[0][2]


# -- Team Aqua / Magma and rivals ----------------------------------------------------------------------

@needs_pret
def test_team_aqua_and_magma_bosses_are_the_leaders_and_admins_and_no_grunt(ex_run):
    got = [x for x in ex_run.read("bosses")["bosses"] if x["kind"] in ("team_leader", "team_admin")]
    assert {x["name"] for x in got} == {"Archie", "Maxie", "Matt", "Shelly", "Tabitha"}
    # every pret trainer constant of those five names (opponents.h; ids differ by place), and nobody else
    want = {v for k, v in _ids().items() if re.fullmatch(r"TRAINER_(ARCHIE|MAXIE|MATT|SHELLY|TABITHA)(_\w+)?", k)}
    assert {x["trainer"] for x in got} == want and len(want) == 10
    assert {x["class_name"] for x in got if x["kind"] == "team_leader"} == {"Aqua Leader", "Magma Leader"}
    assert {x["class_name"] for x in got if x["kind"] == "team_admin"} == {"Aqua Admin", "Magma Admin"}
    assert not [x for x in ex_run.read("bosses")["bosses"] if "grunt" in x["class_name"].lower()]


@needs_pret
def test_rivals_are_by_starter_and_player_gender(ex_run):
    rivals = {x["trainer"]: x for x in ex_run.read("bosses")["bosses"] if x["kind"] == "rival"}
    # pret opponents.h: TRAINER_{BRENDAN,MAY}_<place>_{TREECKO,TORCHIC,MUDKIP} = the rival who meets a player who chose
    # that starter; Brendan is the rival of a female player, May of a male one
    pret = {v: m.groups() for k, v in _ids().items() if (m := re.fullmatch(r"TRAINER_(BRENDAN|MAY)_\w+_(TREECKO|TORCHIC|MUDKIP)", k))}
    assert len(pret) == 30 and set(rivals) == set(pret)
    for tid, (who, starter) in pret.items():
        r = rivals[tid]
        assert (r["name"].upper(), r["variant"]["starter"], r["variant"]["player_gender"]) == \
            (who, starter, "female" if who == "BRENDAN" else "male"), tid
    first = {tid: r for tid, r in rivals.items() if tid in (520, 523, 526)}          # Route 103, Brendan
    assert {r["variant"]["starter"]: r["team"][0]["species_name"] for r in first.values()} == \
        {"MUDKIP": "TREECKO", "TREECKO": "TORCHIC", "TORCHIC": "MUDKIP"}               # the rival has the counter starter
    assert {r["cap"] for r in first.values()} == {15}


# -- areas ----------------------------------------------------------------------------------------------

@needs_pret
def test_areas_start_at_route_101_with_its_pret_wild_mons_and_follow_the_story(ex_run):
    a = ex_run.read("areas")["areas"]
    assert a[0]["id"] == "route-101" and a[0]["order"] == 0
    land = {s["species_name"] for s in a[0]["encounters"]["land"]["slots"]}
    pret = next(e for e in json.loads((PRET / "src/data/wild_encounters.json").read_text())["wild_encounter_groups"][0]["encounters"]
                if e["map"] == "MAP_ROUTE101")["land_mons"]["mons"]
    assert land == {m["species"].removeprefix("SPECIES_") for m in pret} == {"WURMPLE", "POOCHYENA", "ZIGZAGOON"}
    assert [x["order"] for x in a] == list(range(len(a)))
    seg = [x["first_segment"] for x in a if x["first_segment"] is not None]
    assert seg == sorted(seg) and seg[0] == 0 and max(seg) <= 12         # ordered by the story segment they open at
    ids = [x["id"] for x in a]
    assert ids.index("route-101") < ids.index("route-102") < ids.index("route-104") < ids.index("mauville-city") \
        < ids.index("lavaridge-town") < ids.index("mossdeep-city") < ids.index("sootopolis-city")
