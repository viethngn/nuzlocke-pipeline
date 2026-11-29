import json
import struct

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract import story as S
from pipeline.rom.extract.maps import MapInfo
from pipeline.rom.extract.output import Report
from pipeline.world.rom_image import RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


def mp(g, n, sec, name):
    return MapInfo(g, n, 0, sec, name, 0, 0)


def slots(lo, hi, species=1):
    return {"rate": 20, "slots": [{"species": species, "species_name": f"M{species}", "min": lo,
                                   "max": hi, "chance": 100}]}


SEGS = [{"id": f"badge-{i}", "index": i - 1, "cap": c} for i, c in
        enumerate([15, 19, 24, 29, 31, 33, 42, 46], 1)]


def test_area_groups_maps_by_mapsec():
    maps = [mp(0, 16, 16, "Route 104"), mp(0, 17, 16, "Route 104"), mp(0, 18, 20, "Cave"),
            mp(0, 19, 30, "Town")]
    enc = {"0.16": {"methods": {"land": slots(3, 4)}},
           "0.17": {"methods": {"land": slots(2, 5), "water": slots(10, 20, 7)}}}
    ev = [{"type": "item_ball", "map": "0.17", "item": 1}, {"type": "gift_mon", "map": "0.19"},
          {"type": "static_mon", "map": "0.18"}]
    out = S.build_areas(maps, enc, ev, segments=SEGS)
    by = {a["id"]: a for a in out["areas"]}
    r = by["route-104"]
    assert r["maps"] == ["0.16", "0.17"] and set(r["by_map"]) == {"0.16", "0.17"}
    assert r["encounters"]["land"]["slots"] == [{"species": 1, "species_name": "M1", "min": 2, "max": 5}]
    assert r["min_wild_level"] == 2 and len(r["items"]) == 1
    assert by["town"]["gifts"] and by["town"]["has_gifts"] and not by["town"]["has_encounters"]
    assert by["cave"]["statics"] and by["cave"]["min_wild_level"] is None


def test_area_order_by_min_level_and_confirmed_kept():
    maps = [mp(0, 1, 5, "A"), mp(0, 2, 6, "B"), mp(0, 3, 7, "C"), mp(0, 4, 8, "D")]
    enc = {"0.1": {"methods": {"land": slots(10, 12)}}, "0.2": {"methods": {"land": slots(3, 4)}},
           "0.3": {"methods": {"land": slots(10, 11)}}}
    out = S.build_areas(maps, enc, [], segments=SEGS)
    assert [a["id"] for a in out["areas"]] == ["b", "c", "a", "d"]  # highest land max (4, 11, 12), no-wild last
    assert not out["order_confirmed"]
    kept = S.build_areas(maps, enc, [], segments=SEGS, confirmed_order=["d", "c", "b", "a"])
    assert [a["id"] for a in kept["areas"]] == ["d", "c", "b", "a"] and kept["order_confirmed"]
    assert [a["order"] for a in kept["areas"]] == [0, 1, 2, 3]


def tr(i, cls, name, lv, maps, species=1, **kw):
    return {"id": i, "class_name": cls, "name": name, "maps": maps,
            "party": [{"species": species, "species_name": "X", "level": l} for l in lv], **kw}


def fight(tid, script, map_="0.1"):
    return {"type": "trainer_battle", "map": map_, "script": script, "trainer": tid}


# three starters (species 100, 200, 300) and their lines; the rival scripts compare the starter variable
FACTS = {"champion": [4], "elite_four": [3], "starters": ["Sproutle", "Embrit", "Puddlet"],
         "families": [[100, 101], [200, 201], [300, 301]], "rival_starter": {5: 1, 6: 1}}
CLASSES = {"team_admin": [11], "team_leader": [13]}


def world():
    trainers = [
        tr(1, "Leader", "Roxanne", [12, 15], ["11.3"]),
        tr(2, "Leader", "Brawly", [19], ["3.3"]),
        tr(3, "Elite Four", "Sidney", [49], ["16.0"]),
        tr(4, "Champion", "Wallace", [58], ["16.4"]),
        tr(5, "Pkmn Trainer", "May", [5], ["0.18"], species=300, gender="female"),
        tr(6, "Pkmn Trainer", "May", [17], ["0.25"], species=301, gender="female"),
        tr(7, "Aqua Admin", "Matt", [30], ["24.25"], **{"class": 11}),
        tr(8, "Leader", "Roxanne", [37], []),
        tr(9, "Pkmn Trainer", "Wally", [16], ["0.2"]),
        tr(10, "Team Aqua", "Grunt", [10], ["0.1"], **{"class": 3}),
        tr(12, "Pkmn Trainer", "May", [5], ["0.18"], species=100, gender="female"),
        tr(13, "Pkmn Trainer", "May", [5], ["0.18"], species=200, gender="female"),
    ]
    events = [{"type": "badge", "map": "3.3", "badge": 2, "flag": 2152, "script": "0x2"},
              {"type": "badge", "map": "11.3", "badge": 1, "flag": 2151, "script": "0x1"},
              fight(1, "0x1", "11.3"), fight(1, "0x1", "11.3"), fight(2, "0x2", "3.3")]
    return trainers, events


def test_segments_from_badges():
    trainers, events = world()
    rep = Report()
    out = S.build_bosses(trainers, events, rep, FACTS, CLASSES)
    assert [(s["id"], s["cap"]) for s in out["segments"]] == [
        ("badge-1", 15), ("badge-2", 19), ("elite-four-1", 49), ("champion", 58)]
    assert out["segments"][0]["boss"] == "roxanne-1"
    ids = {b["name"] for b in out["bosses"]}
    assert "Wally" not in ids and "Grunt" not in ids
    reroll = next(b for b in out["bosses"] if b["trainer"] == 8)
    assert reroll["kind"] == "gym" and reroll["rematch"] and reroll["segment"] is None
    assert any("incomplete" in c for c in rep.confirmations)  # only 2 badges decoded


def test_gym_leader_is_the_trainer_of_the_badge_script_whatever_his_class():
    """A hack's own class name ("Kapitän") and a badge given on another map than the fight: the script decides."""
    trainers = [tr(1, "Kapitän", "Wilko", [14], ["5.1"]), tr(2, "Leader", "Brawly", [19], ["3.3"])]
    events = [{"type": "badge", "map": "5.2", "badge": 1, "flag": 2151, "script": "0x9"}, fight(1, "0x9", "5.1"),
              fight(2, "0x7", "3.3")]
    out = S.build_bosses(trainers, events, Report())
    assert [(s["id"], s["boss"], s["cap"]) for s in out["segments"]] == [("badge-1", "wilko-1", 14)]
    assert [(b["kind"], b["segment"]) for b in out["bosses"]] == [("gym", "badge-1")]   # Brawly gives no badge


def test_rival_is_the_class_with_a_fight_for_every_starter():
    """"Rin" holds one starter line per fight, one fight per starter; the script's compare names the player's starter
    and the gender bit (1, female) makes the player male. One line missing: no rival."""
    trainers = [tr(1, "Leader", "Roxanne", [15], ["11.3"])] + [
        tr(20 + k, "Rivalin", "Rin", [5], ["0.18"], species=sp, gender="female") for k, sp in enumerate((100, 201, 300))]
    events = [{"type": "badge", "map": "11.3", "badge": 1, "flag": 2151, "script": "0x1"}, fight(1, "0x1", "11.3")]
    facts = {**FACTS, "rival_starter": {20: 2, 21: 0, 22: 1}}
    by = {b["trainer"]: b for b in S.build_bosses(trainers, events, None, facts)["bosses"]}
    assert {i: (by[i]["kind"], by[i]["segment"], by[i]["variant"]) for i in (20, 21, 22)} == {
        20: ("rival", "badge-1", {"starter": "Puddlet", "player_gender": "male"}),
        21: ("rival", "badge-1", {"starter": "Sproutle", "player_gender": "male"}),
        22: ("rival", "badge-1", {"starter": "Embrit", "player_gender": "male"})}
    by = {b["trainer"] for b in S.build_bosses(trainers[:-1], events, None, facts)["bosses"]}
    assert by == {1}


def test_rival_takes_segment_cap():
    trainers, events = world()
    out = S.build_bosses(trainers, events, None, FACTS, CLASSES)
    by = {b["trainer"]: b for b in out["bosses"]}
    assert (by[5]["segment"], by[5]["cap"]) == ("badge-1", 15)
    assert by[5]["variant"] == {"starter": "Embrit", "player_gender": "male"}
    assert by[12]["variant"] == {"starter": None, "player_gender": "male"}     # no compare read: not guessed
    assert (by[6]["segment"], by[6]["cap"]) == ("badge-2", 19)
    assert (by[7]["segment"], by[7]["cap"]) == ("elite-four-1", 49) and by[7]["kind"] == "team_admin"
    assert 7 not in {b["trainer"] for b in S.build_bosses(trainers, events, None, FACTS)["bosses"]}  # no class ids


def test_elite_four_rooms_sort_by_map_number_not_text():
    """Rooms 16.9 and 16.10: as strings "16.10" sorts first; the E4 order is by the numeric map id."""
    trainers, events = world()
    trainers[2] = tr(3, "Elite Four", "Glacia", [53], ["16.10"])
    trainers.append(tr(11, "Elite Four", "Sidney", [49], ["16.9"]))
    segs = S.build_bosses(trainers, events, None, {**FACTS, "elite_four": [3, 11]})["segments"]
    e4 = [s for s in segs if s["kind"] == "elite_four"]
    assert [(s["id"], s["cap"]) for s in e4] == [("elite-four-1", 49), ("elite-four-2", 53)]


def _rom_with(table: bytes):
    return RomImage.from_bytes(b"\xAA" * 64 + table + b"\xAA" * 64)


def test_cap_table_mismatch_reported():
    flags = [2151, 2152, 2153]
    levels = [15, 20, 24]
    table = b"".join(struct.pack("<II", f, l) for f, l in zip(flags, levels))
    found = S.find_level_cap_table(_rom_with(table), flags)
    assert found and found["width"] == 4 and [e["level"] for e in found["entries"]] == levels
    segs = [{"id": f"badge-{i + 1}", "kind": "badge", "flag": f, "cap": c}
            for i, (f, c) in enumerate(zip(flags, [15, 19, 24]))]
    assert S.check_caps(segs, found) == ["badge-2: computed 19, ROM 20"]
    assert S.find_level_cap_table(_rom_with(b"\x00" * 24), flags) is None


EXTRACTED = rom_dir(SEAGLASS) / "extracted"
needs_extracted = pytest.mark.skipif(not (EXTRACTED / "bosses.json").exists(), reason="extracted json not present")


def _stored():
    trainers = json.loads((EXTRACTED / "trainers.json").read_text())
    events = [e for e in json.loads((EXTRACTED / "script_events.json").read_text()) if not e.get("forbidden")]
    bosses = json.loads((EXTRACTED / "bosses.json").read_text())
    for s in bosses["segments"]:
        s.pop("rom_cap", None)          # check_caps adds it after build_bosses
    return trainers, events, bosses


@needs_extracted
def test_seaglass_badge_segments_from_the_badge_scripts_equal_todays():
    trainers, events, bosses = _stored()
    seg = S.build_bosses(trainers, events, Report())["segments"]
    assert seg == bosses["segments"][:8] and [s["kind"] for s in seg] == ["badge"] * 8


@needs_rom
@needs_extracted
def test_seaglass_story():
    """Every segment and cap as before the script rules; the bosses too, less the two rival-named trainers with no
    starter line and no map (853, 854)."""
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables

    trainers, events, bosses = _stored()
    rom = RomImage(ROM_FILE)
    prof = load_profile(SEAGLASS)
    t = prof.rom_tables["trainers"]
    for x in trainers:      # the gender bit, if this trainers.json predates it
        x.setdefault("gender", "female" if rom.u8(int(str(t["addr"]), 0) + x["id"] * int(t["stride"]) + 0x11) & 0x80
                     else "male")
    facts = S.boss_facts(rom, prof, list_maps(rom, prof), events, RomTables(rom, prof))
    assert (facts["champion"], facts["elite_four"]) == ([335], [261, 262, 263, 264])
    out = S.build_bosses(trainers, events, Report(), facts, prof.mechanics.get("boss_classes"))
    assert out["segments"] == bosses["segments"] and out["gym_order_complete"]
    assert out["bosses"] == [b for b in bosses["bosses"] if b["trainer"] not in (853, 854)]
    assert all(b["team"] for b in out["bosses"])
    flags = [e["flag"] for e in sorted((e for e in events if e["type"] == "badge"), key=lambda e: e["badge"])]
    table = S.find_level_cap_table(rom, flags)
    assert table is None or len(table["entries"]) >= 8


def ev_gift(item, name, mp_, move=None):
    e = {"type": "gift_item", "map": mp_, "item": item, "item_name": name}
    if move:
        e["tm_move_name"] = move
    return e


def test_order_ignores_rods_and_water():
    maps = [mp(0, 1, 5, "A"), mp(0, 2, 6, "B"), mp(0, 3, 7, "C")]
    enc = {"0.1": {"methods": {"land": slots(10, 12), "old_rod": slots(2, 2)}},
           "0.2": {"methods": {"land": slots(5, 6)}},
           "0.3": {"methods": {"old_rod": slots(2, 2), "water": slots(8, 9), "super_rod": slots(3, 3)}}}
    out = S.build_areas(maps, enc, [], segments=SEGS)
    by = {a["id"]: a for a in out["areas"]}
    assert [a["id"] for a in out["areas"]] == ["b", "a", "c"]   # c has no trainers or land: last
    assert by["a"]["min_wild_level"] == 2
    assert by["a"]["first_segment"] == 0 and by["a"]["first_segment_basis"] == "land"
    assert by["a"]["first_segment_level"] == 12   # the highest land max, not the lowest min
    assert by["c"]["first_segment_basis"] == "none" and by["c"]["first_segment"] == len(SEGS) - 1


def test_requires_and_availability():
    maps = [mp(0, 1, 5, "Start"), mp(0, 2, 6, "Town"), mp(0, 3, 7, "Route")]
    enc = {"0.1": {"methods": {"land": slots(3, 4), "hidden": slots(3, 3)}},
           "0.3": {"methods": {"land": slots(3, 4), "water": slots(5, 5, 7)}}}
    trainers = [tr(1, "Youngster", "Y", [26], ["0.2"])]   # Town: L26 -> segment 3 (cap 29)
    ev = [ev_gift(684, "Hm03", "0.2", "Surf"), ev_gift(999, "Cheat", "0.1", "Surf") | {"forbidden": "cheat_code"}]
    out = S.build_areas(maps, enc, ev, segments=SEGS, trainers=trainers)
    by = {a["id"]: a for a in out["areas"]}
    assert by["town"]["first_segment"] == 3 and by["town"]["first_segment_basis"] == "trainers"
    r = by["route"]
    assert r["first_segment"] == 0
    assert r["encounters"]["land"]["requires"] == [] and r["encounters"]["land"]["available_from_segment"] == 0
    w = r["encounters"]["water"]
    assert w["requires"] == [{"item": 684, "item_name": "Hm03", "move": "Surf"}, {"badge": 5}]
    assert w["available_from_segment"] == max(3, 5) == 5 and r["by_map"]["0.3"]["water"]["available_from_segment"] == 5
    assert by["start"]["encounters"]["hidden"]["requires"] == []


def test_item_segment_can_exceed_badge_segment():
    maps = [mp(0, 1, 5, "Start"), mp(0, 2, 6, "Late")]
    enc = {"0.1": {"methods": {"water": slots(5, 5)}}}
    trainers = [tr(1, "Y", "Y", [45], ["0.2"])]   # segment 7
    ev = [ev_gift(684, "Hm03", "0.2", "Surf")]
    out = S.build_areas(maps, enc, ev, segments=SEGS, trainers=trainers)
    by = {a["id"]: a for a in out["areas"]}
    assert by["start"]["encounters"]["water"]["available_from_segment"] == 7


def test_sea_town_orders_by_trainers_not_water():
    maps = [mp(0, 1, 5, "Sea"), mp(0, 2, 6, "Early")]
    enc = {"0.1": {"methods": {"water": slots(5, 6)}}, "0.2": {"methods": {"land": slots(8, 9)}}}
    trainers = [tr(1, "Sailor", "S", [20], ["0.1"]), tr(2, "Sailor", "Nowhere", [60], [])]
    out = S.build_areas(maps, enc, [], segments=SEGS, trainers=trainers)
    assert [a["id"] for a in out["areas"]] == ["early", "sea"]
    sea = out["areas"][1]
    assert sea["first_segment"] == 2 and sea["first_segment_basis"] == "trainers" and sea["first_segment_level"] == 20


def test_gym_and_boss_maps_do_not_set_first_segment():
    maps = [mp(0, 1, 5, "Town"), mp(0, 2, 5, "Town"), mp(0, 3, 5, "Town"), mp(0, 4, 6, "Other")]
    enc = {"0.1": {"methods": {"land": slots(3, 4)}}}
    trainers = [tr(1, "Youngster", "Y", [6], ["0.1"]), tr(2, "Gym Trainer", "G", [30], ["0.2"]),
                tr(3, "Rival", "R", [40], ["0.3"])]
    ev = [{"type": "badge", "map": "0.2", "badge": 1}]
    out = S.build_areas(maps, enc, ev, segments=SEGS, trainers=trainers, boss_maps={"0.3"})
    t = {a["id"]: a for a in out["areas"]}["town"]
    assert t["first_segment"] == 0 and t["first_segment_level"] == 6 and t["first_segment_basis"] == "trainers"


def test_gym_only_area_falls_back_to_gym_trainers():
    maps = [mp(0, 1, 5, "Gymtown")]
    trainers = [tr(1, "Leader", "L", [30], ["0.1"])]
    ev = [{"type": "badge", "map": "0.1", "badge": 1}]
    out = S.build_areas(maps, {}, ev, segments=SEGS, trainers=trainers)
    a = out["areas"][0]
    assert (a["first_segment"], a["first_segment_basis"], a["first_segment_level"]) == (4, "gym", 30)


def test_rods_by_item_name_and_unlocatable_null_with_note():
    from pipeline.rom.extract.output import Report
    maps = [mp(0, 1, 5, "Pond"), mp(0, 2, 6, "Dock")]
    enc = {"0.1": {"methods": {"land": slots(3, 3), "old_rod": slots(2, 2), "good_rod": slots(10, 10), "super_rod": slots(20, 20),
                                "rock_smash": slots(5, 5)}}}
    trainers = [tr(1, "Y", "Y", [17], ["0.2"])]   # Dock: segment 1
    ev = [ev_gift(709, "Old Rod", "0.2"), {"type": "item_ball", "map": "0.2", "item": 710, "item_name": "Good Rod"}]
    rep = Report()
    out = S.build_areas(maps, enc, ev, segments=SEGS, trainers=trainers, report=rep)
    m = {a["id"]: a for a in out["areas"]}["pond"]["encounters"]
    assert m["old_rod"]["requires"] == [{"item": 709, "item_name": "Old Rod"}]
    assert m["old_rod"]["available_from_segment"] == 1 and m["good_rod"]["available_from_segment"] == 1
    assert m["super_rod"]["available_from_segment"] is None and m["super_rod"]["requires"] == [{"item_name": "Super Rod"}]
    assert m["rock_smash"]["available_from_segment"] is None
    assert m["rock_smash"]["requires"] == [{"item_name": "Rock Smash", "move": "Rock Smash"}, {"badge": 3}]
    assert any("Super Rod" in n for n in rep.notes) and any("Rock Smash" in n for n in rep.notes)
    assert any("HM badge requirements: Cut 1" in n and "base reference" in n for n in rep.notes)


def test_unplaced_bosses():
    trainers, events = world()
    trainers += [tr(11, "Pkmn Trainer", "May", [5], [], species=300), tr(14, "Leader", "Roxanne", [10], [])]
    rep = Report()
    out = S.build_bosses(trainers, events, rep, FACTS, CLASSES)
    by = {b["trainer"]: b for b in out["bosses"]}
    assert by[11]["placed"] is False and "rematch" not in by[11] and by[11]["segment"] is None
    assert by[8]["rematch"] and "rematch" not in by[14]   # only a higher-level copy is a rematch
    assert not any(n.startswith("unplaced") for n, _, _ in rep.checks)
    assert len(rep.notes) == 3 and all(n.startswith("unplaced") for n in rep.notes)
    assert any(n.startswith("unplaced (rematch): ") and " L" in n for n in rep.notes)
    md = rep.render()
    assert md.index("## Checks") < md.index("## Notes") < md.index("## Tables")
    assert "- unplaced" in md


@needs_rom
def test_seaglass_availability():
    ex = rom_dir(SEAGLASS) / "extracted"
    areas = json.loads((ex / "areas.json").read_text())["areas"]
    by = {a["id"]: a for a in areas}
    assert by["route-103"]["encounters"]["water"]["available_from_segment"] >= 5
    pet = by["petalburg-city"]
    assert pet["encounters"]["water"]["available_from_segment"] >= pet["first_segment"]
    surf = max(r["available_from_segment"] for r in [pet["encounters"]["water"]])
    assert surf >= 5
    dew = by["dewford-town"]
    for k in ("old_rod",):
        if k in by["route-103"]["encounters"]:
            assert by["route-103"]["encounters"][k]["available_from_segment"] >= dew["first_segment"]
    for a in areas:
        for k, m in a["encounters"].items():
            if k.endswith("_rod") and m["available_from_segment"] is not None and k == "old_rod":
                assert m["available_from_segment"] >= dew["first_segment"]


def test_slug_folds_accents():
    assert S.slug("Flabébé") == "flabebe"
    assert S.slug("Poké Ball") == "poke-ball"
    assert S.slug("Nidoran♀") == "nidoran-f" and S.slug("Nidoran♂") == "nidoran-m"     # two species, two slugs
    assert S.old_slug("Nidoran♂") == S.old_slug("Nidoran♀") == "nidoran"                  # what old ids hold


def test_by_map_counts_the_methods_of_every_header_variant():
    """A later variant (picked by a story variable) may add a table the first lacks: the gate must see it."""
    maps = [mp(0, 16, 16, "Route 104")]
    enc = {"0.16": {"methods": {"land": slots(3, 4)}, "variants": [{"methods": {"land": slots(5, 6), "old_rod": slots(5, 10, 7)}}]}}
    r = S.build_areas(maps, enc, [], segments=SEGS)["areas"][0]
    assert set(r["by_map"]["0.16"]) == {"land", "old_rod"}
    assert r["by_map"]["0.16"]["land"]["slots"][0]["min"] == 3          # the first variant's table stays the one shown
