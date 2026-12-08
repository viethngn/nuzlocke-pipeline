"""Field and state constants on expansion 1.15.2 (D-534): trainerbattle id offset, bag pockets, badge flags, timed
encounters, level caps with badges after the league, field-move unlocks and rules, SaveBlock1 priors. Synthetic data
and the committed H&S profile / extracted files; the ROM test skips without the ROM."""
import json
import shutil
import struct
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.travel import GateView
from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.rules import Rules, cap_lifted, level_cap, segment_index
from pipeline.rom.discover.m1 import save_block1_priors, step_location
from pipeline.rom.discover.core import Found
from pipeline.rom.extract.items import find_exp_share, pocket_off
from pipeline.rom.field_moves import find_field_moves
from pipeline.rom.profile import load_profile
from pipeline.state.bag import ENUM_ORDER, NOT_DISCOVERED, find_pockets, name_pockets, pocket_order, read_bag
from pipeline.state.reader import _engine_badge_flags

ROOT = Path(__file__).resolve().parent.parent
HNS = "pokemon-hns-79ee6df0"
HNS_DIR = ROOT / "roms" / HNS
HNS_ORDER = ("Items", "Medicine", "Poké Balls", "TM/HM", "Berries", "Key Items")


@pytest.fixture(scope="module")
def hns():
    return load_profile(HNS)


def seaglass_like():
    return NS(rom_id=None, layout="expansion", mechanics={"engine": "pokeemerald-expansion 1.9.3"}, symbols={},
              layouts={})


# -- a. trainerbattle ------------------------------------------------------------------------------------------------

class Rom:
    def __init__(self, data: bytes):
        self.data = data

    def u8(self, a):
        return self.data[a]

    def u16(self, a):
        return struct.unpack_from("<H", self.data, a)[0]


def test_trainer_id_is_at_plus_3_in_the_fixed_trainerbattle(hns):
    ex = object.__new__(Executor)
    # 1.15.2: op, flags 0x04, localIdA 1, trainerA 402
    ex.profile, ex.rom = hns, Rom(bytes([0x5C, 0x04, 0x01]) + struct.pack("<H", 402) + bytes(40))
    assert ex._trainer_id(0) == 402
    old = object.__new__(Executor)
    # 1.9.3: op, type 0, trainer 265
    old.profile, old.rom = seaglass_like(), Rom(bytes([0x5C, 0x00]) + struct.pack("<H", 265) + bytes(10))
    assert old._trainer_id(0) == 265


# -- b. bag ----------------------------------------------------------------------------------------------------------

def test_pocket_order_follows_the_engine_enum(hns):
    assert pocket_order(hns) == HNS_ORDER
    assert pocket_order(seaglass_like()) == ENUM_ORDER and pocket_order(None) == ENUM_ORDER


def test_medicine_pocket_is_found_and_named_by_enum_order(hns):
    key = 0x1234
    items = {"17": {"name": "Potion", "pocket": "Medicine"}, "4": {"name": "Poke Ball", "pocket": "Poké Balls"}}
    slots = [(17, 3), (0, 0), (4, 5), (0, 0)]
    sb1 = b"".join(struct.pack("<HH", i, q ^ key if i else key) for i, q in slots)
    got = find_pockets(sb1, key, items, 8, set(HNS_ORDER))
    assert set(got) == {"Medicine", "Poké Balls"}
    assert find_pockets(sb1, key, items, 8) .keys() == {"Poké Balls"}     # the 1.9.3 names know no Medicine
    table = [(0, 30), (120, 20), (200, 16)]          # Items, Medicine, Poké Balls in H&S's enum order
    named = name_pockets(table, {"Poké Balls": 200}, pocket_order(hns))
    assert [r["name"] for r in named] == ["Items", "Medicine", "Poké Balls"]
    assert read_bag(None, NS(symbols={}, layouts={}, rom_id=HNS, layout="expansion", mechanics=hns.mechanics),
                    {}) == {p: NOT_DISCOVERED for p in HNS_ORDER}


def test_exp_share_key_pocket_by_the_enum_and_pocket_off_unread():
    # base 1.15.2: POCKET_KEY_ITEMS is 4; a tables object without pocket_names must not read 4 as "Berries"
    it = NS(pocket=4, field_use_func=0)
    tables = NS(from_layout=True, _L={"item": {"pockets": {"POCKET_KEY_ITEMS": 4}}}, item_id=lambda n: 7,
                item=lambda i: it, profile=NS(rom_tables={"items": {"addr": "0x08000000", "stride": 44}}))
    assert find_exp_share(None, tables)["kind"] == "party"
    assert pocket_off(tables) is None


# -- c. badge flags --------------------------------------------------------------------------------------------------

def test_reader_badge_flags_from_the_engine(hns):
    assert _engine_badge_flags(hns) == list(range(0x880, 0x890))
    assert _engine_badge_flags(seaglass_like()) is None


# -- d/e. timed encounters -------------------------------------------------------------------------------------------

def slot(sid, name, chance, time):
    return {"species": sid, "species_name": name, "min": 2, "max": 3, "chance": chance, "time": time}


@pytest.fixture
def timed_ex(tmp_path):
    ext = tmp_path / "extracted"
    ext.mkdir()
    shutil.copy(HNS_DIR / "profile.json", tmp_path / "profile.json")
    land = [slot(16, "Pidgey", 60, "day"), slot(161, "Sentret", 40, "day"),
            slot(163, "Hoothoot", 70, "night"), slot(19, "Rattata", 30, "night")]
    water = [slot(60, "Poliwag", 100, "night")]           # a night-only table: Day has none, so none then
    areas = {"areas": [{"id": "route-29", "name": "Route 29", "maps": ["0.11"], "encounters": {},
                        "by_map": {"0.11": {"land": {"slots": land}, "water": {"slots": water}}}}]}
    (ext / "areas.json").write_text(json.dumps(areas))
    (ext / "species.json").write_text(json.dumps({str(s): {"name": n, "family": s} for s, n in
                                                  ((16, "Pidgey"), (161, "Sentret"), (163, "Hoothoot"), (19, "Rattata"),
                                                   (60, "Poliwag"))}))
    return L.Extracted(ext)


def test_area_info_lists_chances_per_time_and_the_clock_unread(timed_ex):
    tod = timed_ex.time_of_day
    assert tod["times"] == ["morning", "day", "evening", "night"] and tod["fallback"] == "day"
    assert tod["hours"]["day"] == [10, 18] and tod["hours"]["night"] == [19, 6]     # hns include/constants/rtc.h GEN_8+
    m = L.area_info(timed_ex, area="route-29")["by_map"][0]["methods"]
    land = m["land"]
    assert "families" not in land and land["time_now"] is None and "time_now" in land["unknown"]
    rows = {tuple(r["times"]): r for r in land["by_time"]}
    assert set(rows) == {("morning", "day", "evening"), ("night",)}     # morning and evening fall back to day
    for r in rows.values():
        assert sum(f["chance"] for f in r["families"]) == 100
    assert [f["family_name"] for f in rows[("night",)]["families"]] == ["Hoothoot", "Rattata"]
    water = {tuple(r["times"]): r for r in m["water"]["by_time"]}
    assert water[("morning", "day", "evening")]["families"] == []
    loc = L._locations(timed_ex, 163)
    assert loc[0]["chance_by_time"] == {"morning": 0, "day": 0, "evening": 0, "night": 70} and "chance" not in loc[0]


def test_untimed_area_keeps_its_families(timed_ex):
    a = timed_ex.areas["route-29"]
    for t in a["by_map"]["0.11"].values():
        for x in t["slots"]:
            del x["time"]
    land = L.area_info(timed_ex, area="route-29")["by_map"][0]["methods"]["land"]
    assert "by_time" not in land and sum(f["chance"] for f in land["families"]) == 200


# -- f. caps after the league ----------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def hns_bosses():
    b = json.loads((HNS_DIR / "extracted" / "bosses.json").read_text())
    return b["segments"], b["bosses"]


def test_badge_segments_after_the_league(hns_bosses):
    segs, bosses = hns_bosses
    caps = {s["id"]: s["cap"] for s in segs}
    assert level_cap(segs, Rules(), 7, bosses, None) == caps["badge-8"]
    league = [(8, f"ELITE FOUR {n}", "won", None) for n in ("WILL", "KOGA", "BRUNO", "KAREN")]
    assert level_cap(segs, Rules(), 8, bosses, league[:1]) == caps["elite-four-2"]
    beaten = league + [(8, "CHAMPION LANCE", "won", None)]
    assert segs[segment_index(segs, 8, bosses, beaten)]["id"] == "badge-9"          # league beaten: Kanto's first gym
    assert level_cap(segs, Rules(), 9, bosses, None) == caps["badge-10"]            # no battle evidence needed
    rematch = beaten + [(12, "ELITE FOUR WILL", "lost", None)]                       # a league rematch: never a cap
    assert segs[segment_index(segs, 12, bosses, rematch)]["id"] == "badge-13"
    assert level_cap(segs, Rules(), 16, bosses, None) == caps["badge-16"]


def test_champion_league_cap_ends_after_the_league(hns_bosses):
    segs, bosses = hns_bosses
    caps = {s["id"]: s["cap"] for s in segs}
    champ = Rules(league_cap="champion")
    assert level_cap(segs, champ, 8, bosses, None) == caps["champion"]
    begun = [{"badges": 8, "trainer": "ELITE FOUR WILL", "outcome": "won"}]
    assert cap_lifted(segs, champ, 8, bosses, begun)
    assert not cap_lifted(segs, champ, 10, bosses, begun)
    assert level_cap(segs, champ, 10, bosses, None, begun) == caps["badge-11"]


# -- g. field moves --------------------------------------------------------------------------------------------------

def test_one_rule_per_move_and_unlocks_for_unscripted_moves():
    scripts = [{"script": "0x1", "move": "Cut", "badge": 2, "badge_flag": "0x881", "check": "checkpartymove"},
               {"script": "0x2", "move": "Strength", "badge": 3, "badge_flag": "0x882",
                "check": "checkitem+checkpartymove"}]
    fm = find_field_moves(scripts, {"Surf": {"badge": 4, "evidence": "gFieldMoveInfo Surf"},
                                    "Cut": {"badge": 2, "evidence": "gFieldMoveInfo Cut"}})
    assert fm["rule"] is None and fm["rules"] == {"Cut": "party_knows", "Strength": None}
    assert fm["badges"]["Surf"] == 4 and fm["evidence"]["Surf"] == "gFieldMoveInfo Surf"
    assert fm["badges"]["Cut"] == 2 and "obstacle script" in fm["evidence"]["Cut"]
    view = GateView(badges={2, 3}, hm={"Cut": False, "Strength": False}, rule=None, rules=fm["rules"],
                    party_knows={"Cut": True, "Strength": True}, hm_badges=fm["badges"])
    assert view.check({"kind": "gate", "gate": "cut"})[0]                       # party_knows: no HM needed
    assert not view.check({"kind": "gate", "gate": "strength"})[0]              # both: the HM too


ROM = HNS_DIR / "rom" / "Pokémon Heart and Soul (v2.0.6).gba"


@pytest.mark.skipif(not ROM.exists(), reason="H&S ROM not present")
def test_field_move_unlocks_read_from_the_rom(hns):
    from pipeline.rom.extract.scan import badge_flags
    from pipeline.rom.field_moves import find_field_move_unlocks
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage
    rom = RomImage(ROM)
    got, where = find_field_move_unlocks(rom, RomTables(rom, hns), badge_flags(hns))
    # hns src/field_move.c IsFieldMoveUnlocked_* under IS_HNS
    assert {m: u["badge"] for m, u in got.items()} == {"Cut": 2, "Flash": 1, "Rock Smash": 1, "Strength": 3,
                                                       "Surf": 4, "Fly": 5, "Dive": 7, "Waterfall": 8}, where


# -- i. SaveBlock1 priors --------------------------------------------------------------------------------------------

class WarpClient:
    """SaveBlock1 at 0x02025A00 whose pos (+4..7) and location (+8..) change across a warp (H&S: saveVersion at 0)."""

    def __init__(self):
        before, after = bytearray(0x100), bytearray(0x100)
        before[4:12] = bytes([5, 0, 9, 0, 0, 11, 0, 0])
        after[4:12] = bytes([3, 0, 7, 0, 5, 4, 0, 0])
        self.blobs, self.n = [bytes(before), bytes(after)], 0

    def advance(self, n):
        pass

    def read(self, a, n):
        if n == 4:
            return struct.pack("<I", 0x02025A00)
        self.n += 1
        return self.blobs[self.n - 1]


def test_location_discovery_takes_the_layout_prior(hns):
    pri = save_block1_priors(hns)
    assert (pri["pos"], pri["location"]) == (4, 8)
    assert save_block1_priors(seaglass_like()) == {}
    out = Found()
    out.add("gSaveBlock1Ptr", 0x03005D8C, 4, "test")
    assert step_location(WarpClient(), lambda q: "", out, pri["location"]) == 8


# -- fix round 1 -----------------------------------------------------------------------------------------------------

def test_champion_mode_cap_after_the_league_is_the_next_badge(hns_bosses):
    segs, bosses = hns_bosses
    names = ["ELITE FOUR WILL", "ELITE FOUR KOGA", "ELITE FOUR BRUNO", "ELITE FOUR KAREN", "CHAMPION LANCE"]
    battles = [(8, n, "won", None) for n in names]
    begun = [{"badges": 8, "trainer": n, "outcome": "won"} for n in names]
    default = level_cap(segs, Rules(), 8, bosses, battles, begun)
    assert default == 66                                                            # badge 9's segment
    champ = Rules(league_cap="champion")
    assert not cap_lifted(segs, champ, 8, bosses, begun)
    assert level_cap(segs, champ, 8, bosses, battles, begun) == default
    assert cap_lifted(segs, champ, 8, bosses, begun[:4])                            # still in the league: lifted


def test_seaglass_league_stays_lifted_after_the_champion():
    fix = json.loads((Path(__file__).parent / "fixtures" / "bosses_seaglass_league.json").read_text())
    segs, bosses = fix["segments"], fix["bosses"]
    four = [b for b in bosses if b["id"] in {s["boss"] for s in segs if s.get("kind") == "elite_four"}]
    champ = next(b for b in bosses if b["id"] == segs[-1]["boss"])
    begun = [{"badges": 8, "trainer": f"{b['class_name']} {b['name']}", "outcome": "won"} for b in [*four, champ]]
    assert cap_lifted(segs, Rules(league_cap="champion"), 8, bosses, begun)     # the league is the end: unchanged


def test_a_script_that_also_checks_a_flag_keeps_both_checks():
    scripts = [{"script": "0x1", "move": "Cut", "badge": 2, "badge_flag": "0x881", "check": "checkpartymove",
                "other_flags": ["0x123"]},
               {"script": "0x3", "move": "Rock Smash", "badge": 1, "badge_flag": "0x880", "check": "checkpartymove"},
               {"script": "0x2", "move": "Strength", "badge": 3, "badge_flag": "0x882",
                "check": "checkitem+checkpartymove"}]
    fm = find_field_moves(scripts)
    assert fm["rules"] == {"Cut": None, "Rock Smash": "party_knows", "Strength": None}
    assert "also checkflag 0x123" in fm["evidence"]["rule"]


def test_find_encounter_time_basis_for_rods(tmp_path, monkeypatch):
    from pipeline.exec import field as F
    ext = tmp_path / HNS / "extracted"
    ext.mkdir(parents=True)
    shutil.copy(HNS_DIR / "profile.json", tmp_path / HNS / "profile.json")
    enc = {"0.11": {"methods": {"old_rod": {"slots": [slot(129, "Magikarp", 100, "day")]},
                                "super_rod": {"slots": [slot(130, "Gyarados", 100, "night")]}}}}
    (ext / "encounters.json").write_text(json.dumps(enc))
    monkeypatch.setattr(F.profile_io, "rom_dir", lambda rid: tmp_path / rid)
    fx = object.__new__(Executor)
    fx.profile = NS(rom_id=HNS)
    s = NS(map_group=0, map_num=11)
    got = fx._time_basis(s, "rod")["time_of_day"]["by_rod"]
    assert got["old_rod"]["night"] == ["Magikarp"] and got["super_rod"]["day"] == []
    assert list(fx._time_basis(s, "super_rod")["time_of_day"]["by_rod"]) == ["super_rod"]


def test_a_broken_profile_is_not_read_as_untimed(tmp_path):
    ext = tmp_path / "extracted"
    ext.mkdir()
    (tmp_path / "profile.json").write_text("{not json")
    with pytest.raises(ValueError):
        L.Extracted(ext).time_of_day


def test_engine_badge_flags_are_cached(hns, monkeypatch):
    import pipeline.rom.extract.scan as scan
    _engine_badge_flags(hns)
    monkeypatch.setattr(scan, "badge_flags", lambda p: pytest.fail("layout reloaded"))
    assert _engine_badge_flags(hns) == list(range(0x880, 0x890))


# -- free gym order (D-539, option C) --------------------------------------------------------------------------------

@pytest.mark.parametrize("rom", ["seaglass-3.0-b9f4d332", "emerald-us-f3ae0881"])
def test_lowest_unbeaten_cap_equals_the_count_on_ordered_roms(rom):
    b = json.loads((ROOT / "roms" / rom / "extracted" / "bosses.json").read_text())
    segs, bosses = b["segments"], b["bosses"]
    for rules in (Rules(), Rules(league_cap="champion")):
        for n in range(len(segs) + 1):
            in_order = list(range(1, n + 1))
            assert level_cap(segs, rules, n, bosses, []) == level_cap(segs, rules, n, bosses, [], None, in_order)


def test_pryce_beaten_early_is_never_the_cap(hns_bosses):
    segs, bosses = hns_bosses
    caps = {s["id"]: s["cap"] for s in segs}
    for rules in (Rules(), Rules(league_cap="champion")):
        owned = [1, 2, 3, 4, 7]                                                      # Pryce 5th
        assert level_cap(segs, rules, 5, bosses, None, None, owned) == caps["badge-5"]          # Chuck 31
        assert level_cap(segs, rules, 6, bosses, None, None, owned + [5]) == caps["badge-6"]    # Jasmine, not Pryce
        assert level_cap(segs, rules, 6, bosses, None, None, owned + [6]) == caps["badge-5"]


def test_kanto_out_of_order_takes_the_lowest_unbeaten_cap(hns_bosses):
    segs, bosses = hns_bosses
    caps = {s["id"]: s["cap"] for s in segs}
    owned = list(range(1, 9)) + [10]                                                  # Misty before Brock
    assert level_cap(segs, Rules(), 9, bosses, None, None, owned) == caps["badge-11"]   # Lt. Surge 60, not Misty 63
    owned += [11, 12]
    assert level_cap(segs, Rules(), 11, bosses, None, None, owned) == caps["badge-14"]  # Janine 64
    assert level_cap(segs, Rules(), 16, bosses, None, None, list(range(1, 17))) == 69   # after the last badge: open
    names = ["ELITE FOUR WILL", "ELITE FOUR KOGA", "ELITE FOUR BRUNO", "ELITE FOUR KAREN", "CHAMPION LANCE"]
    battles = [(8, n, "won", None) for n in names]
    begun = [{"badges": 8, "trainer": n, "outcome": "won"} for n in names]
    for rules in (Rules(), Rules(league_cap="champion")):                            # the league beaten: C on Kanto
        assert level_cap(segs, rules, 8, bosses, battles, begun, list(range(1, 9))) == caps["badge-11"]
    champ = Rules(league_cap="champion")
    assert level_cap(segs, champ, 8, bosses, None, None, list(range(1, 9))) == caps["champion"]   # league unchanged
    assert level_cap(segs, champ, 8, bosses, None, begun[:1], list(range(1, 9))) is None


def test_unread_or_mismatched_badges_fall_back_to_the_count(hns_bosses):
    segs, bosses = hns_bosses
    caps = {s["id"]: s["cap"] for s in segs}
    assert level_cap(segs, Rules(), 5, bosses, None, None, None) == caps["badge-6"]
    assert level_cap(segs, Rules(), 5, bosses, None, None, 5) == caps["badge-6"]                # a count, not a set
    assert level_cap(segs, Rules(), 4, bosses, None, None, [1, 2, 3, 4, 7]) == caps["badge-5"]  # guarded count below
    assert level_cap(segs, Rules(), None, bosses, None, None, [1, 2, 3, 4, 7]) is None
    assert level_cap(segs, Rules(), 4, bosses, None, None, list(range(1, 17))) == caps["badge-5"]  # a stale all-flags read


def test_an_unconfirmed_badge_never_shows_a_beaten_leaders_higher_cap(hns_bosses):
    segs, bosses = hns_bosses
    caps = {s["id"]: s["cap"] for s in segs}
    read = list(range(1, 9)) + [10, 11]                       # Surge beaten after Misty, the ledger still at 9
    assert level_cap(segs, Rules(), 9, bosses, None, None, read) == caps["badge-12"]    # Erika 62, never Misty's 63
    assert level_cap(segs, Rules(), 10, bosses, None, None, read) == caps["badge-12"]   # confirmed: the same


def test_engine_state_and_next_boss_use_the_owned_badges(hns_bosses, tmp_path):
    from pipeline.run.state import snapshot_from
    segs, bosses = hns_bosses
    st = NS(badges=[1, 2, 3, 4, 7], map_group=0, map_num=0, frame=0, mode="overworld", x=0, y=0, party=[], money=0)
    snap = snapshot_from(st, None, None, {"bosses": {"segments": segs, "bosses": bosses}}, None, 0, rules=Rules())
    assert snap["level_cap"] == 31
    ext = tmp_path / "extracted"
    ext.mkdir()
    shutil.copy(HNS_DIR / "extracted" / "bosses.json", ext / "bosses.json")
    nb = L.next_boss(L.Extracted(ext), None, st, Rules())
    assert (nb["segment"], nb["cap"]) == ("badge-5", 31)
    from pipeline.nuzlocke.engine import RulesEngine
    from pipeline.nuzlocke.rules import load_rules
    run = tmp_path / "run"
    run.mkdir()
    (run / "events.jsonl").write_text(json.dumps({"id": "e1", "type": "badge", "data": {"badge": 5}}) + "\n")
    eng = RulesEngine(run, load_rules(run), ext)
    assert (eng.state_cap(st), eng.cap(5)) == (31, 36)
