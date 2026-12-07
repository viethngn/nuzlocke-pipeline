"""M6 Task 6: trainers, encounters and trades extracted from the vanilla Emerald ROM (a temp copy of its rom dir).

Expected values are pret/pokeemerald @ acea1ac (.scratch/pret/pokeemerald), file cited per assertion. Tests marked
`pret` also cross-check every entry against pret's own source and skip when the checkout is absent.
"""
import json
import re
import shutil
from pathlib import Path

import pytest

from pipeline.paths import rom_dir

EMERALD = "emerald-us-f3ae0881"
SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILES = sorted((rom_dir(EMERALD) / "rom").glob("*.gba"))
pytestmark = pytest.mark.skipif(not ROM_FILES, reason="Emerald ROM not present")
PRET = Path(__file__).resolve().parents[1] / ".scratch" / "pret" / "pokeemerald"
needs_pret = pytest.mark.skipif(not PRET.exists(), reason="pret checkout absent")
norm = lambda s: re.sub(r"[^A-Z0-9]", "", s.upper())   # ROM text vs C names: MR. MIME / MR_MIME, DOUBLE-EDGE / DOUBLE_EDGE


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Run the tables command, the table finders and the maps, trainers, encounters and trades steps on a temp copy."""
    import pipeline.cli as cli
    import pipeline.rom.extract as ex
    import pipeline.rom.extract.output as out
    import pipeline.rom.profile as pm
    from pipeline.rom.extract.output import Report
    from pipeline.rom.extract.trades import step_trades
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage

    tmp = tmp_path_factory.mktemp("emerald")
    (tmp / "rom").mkdir()
    (tmp / "rom" / ROM_FILES[0].name).symlink_to(ROM_FILES[0].resolve())
    shutil.copy(rom_dir(EMERALD) / "profile.json", tmp / "profile.json")
    mp = pytest.MonkeyPatch()
    for mod in (cli, ex, out, pm):
        mp.setattr(mod, "rom_dir", lambda i: tmp)
    try:
        assert cli.cmd_tables(type("A", (), {"rom_id": EMERALD, "json": False})()) == 0
        profile = pm.load_profile(EMERALD)
        rom = RomImage(tmp / "rom" / ROM_FILES[0].name)
        for name, finder in (ex._finders() | ex._vanilla_finders(profile)).items():   # what run_extract does first
            if name in ("map_groups", "region_map_names", "trainers", "trainer_class_names"):
                found = finder(rom, trainers=profile.rom_tables.get("trainers")) \
                    if name == "trainer_class_names" else finder(rom)
                assert found, name
                profile.rom_tables[name] = dict(found) | {"addr": f"0x{found['addr']:08X}"}
        ctx = ex.ExtractCtx(EMERALD, rom, profile, RomTables(rom, profile), Report())
        ex._step_maps(ctx)
        ex.STEPS["trainers"].fn(ctx)
        ex.STEPS["encounters"].fn(ctx)
        step_trades(ctx)
        read = lambda n: json.loads((tmp / "extracted" / f"{n}.json").read_text())
        yield type("W", (), {"trainers": read("trainers"), "encounters": read("encounters"), "trades": read("trades"),
                             "ctx": ctx, "rom": rom, "profile": profile, "report": ctx.report})
    finally:
        mp.undo()


def by_id(w, i):
    return w.trainers[i]


def mon(m):
    return (m["species_name"], m["level"])


# -- trainers -----------------------------------------------------------------------------

def test_roxanne(world):   # pret trainers.h:3184 TRAINER_ROXANNE_1 (id 265, opponents.h:269); trainer_parties.h:3367 sParty_Roxanne1
    r = by_id(world, 265)
    assert (r["name"], r["class_name"], r["gender"], r["double"]) == ("Roxanne", "Leader", "female", False)
    assert [mon(m) for m in r["party"]] == [("GEODUDE", 12), ("GEODUDE", 12), ("NOSEPASS", 15)]
    assert [m["move_names"] for m in r["party"]] == [["TACKLE", "DEFENSE CURL", "ROCK THROW", "ROCK TOMB"]] * 2 + \
        [["BLOCK", "HARDEN", "TACKLE", "ROCK TOMB"]]
    assert [m["item_name"] for m in r["party"]] == [None, None, "ORAN BERRY"]
    assert [m["ivs"]["hp"] for m in r["party"]] == [12, 12, 24]      # iv 100, 100, 200 * 31 / 255 (battle_main.c:2013)
    assert not any(m["computed_moves"] for m in r["party"])
    assert [x["item_name"] for x in r["items"]] == ["POTION", "POTION"]
    assert all(m["nature"] is None and m["ability"] is None and m["ability_name"] is None for m in r["party"])


def test_brawly_and_wattson(world):   # pret trainer_parties.h:3391 sParty_Brawly1, :3415 sParty_Wattson1 (ids 266, 267)
    b, w = by_id(world, 266), by_id(world, 267)
    assert b["name"] == "Brawly" and [mon(m) for m in b["party"]] == [("MACHOP", 16), ("MEDITITE", 16), ("MAKUHITA", 19)]
    assert b["party"][1]["move_names"] == ["FOCUS PUNCH", "LIGHT SCREEN", "REFLECT", "BULK UP"]
    assert b["party"][2]["item_name"] == "SITRUS BERRY"
    assert w["name"] == "Wattson" and [mon(m) for m in w["party"]] == \
        [("VOLTORB", 20), ("ELECTRIKE", 20), ("MAGNETON", 22), ("MANECTRIC", 24)]
    assert w["party"][0]["move_names"] == ["ROLLOUT", "SPARK", "SELFDESTRUCT", "SHOCK WAVE"]
    assert [m["ivs"]["hp"] for m in w["party"]] == [24, 24, 26, 30]      # iv 200, 200, 220, 250


def test_wallace_items_and_custom_moves(world):   # pret trainers.h:4024 TRAINER_WALLACE (id 335), trainer_parties.h:4414
    w = by_id(world, 335)
    assert (w["name"], w["class_name"]) == ("Wallace", "Champion")
    assert [mon(m) for m in w["party"]] == [("WAILORD", 57), ("TENTACRUEL", 55), ("LUDICOLO", 56), ("WHISCASH", 56),
                                            ("GYARADOS", 56), ("MILOTIC", 58)]
    last = w["party"][-1]
    assert last["level"] == 58 and last["item_name"] == "SITRUS BERRY"
    assert last["move_names"] == ["RECOVER", "SURF", "ICE BEAM", "TOXIC"] and not last["computed_moves"]
    assert [x["item_name"] for x in w["items"]] == ["FULL RESTORE"] * 4 and last["ivs"]["hp"] == 31


def test_steven_last_level(world):   # pret trainer_parties.h:11598 sParty_Steven: METAGROSS 78 holds SITRUS_BERRY
    s = by_id(world, 804)
    assert s["name"] == "Steven" and s["class"] == 0x32
    assert mon(s["party"][-1]) == ("METAGROSS", 78) and s["party"][-1]["item_name"] == "SITRUS BERRY"


def test_default_moves_trainer_is_computed(world):   # pret trainer_parties.h:1 sParty_Sawyer1: NoItemDefaultMoves, GEODUDE 21
    sawyer = next(t for t in world.trainers if t["name"] == "Sawyer")
    m = sawyer["party"][0]
    assert mon(m) == ("GEODUDE", 21) and m["computed_moves"] and m["moves"] and "ivs" not in m   # iv 0 -> no ivs key


def test_rival_class_and_class_names(world):
    # pret constants/trainers.h:340 TRAINER_CLASS_RIVAL 0x32, whose name is "{PKMN} TRAINER" (text/trainer_class_names.h:52)
    brendan = by_id(world, 523)     # opponents.h:527 TRAINER_BRENDAN_ROUTE_103_TREECKO
    assert brendan["name"] == "Brendan" and brendan["class"] == 0x32 and brendan["class_name"] == "Pkmn Trainer"
    assert by_id(world, 261)["class_name"] == "Elite Four" and by_id(world, 261)["name"] == "Sidney"
    t = world.profile.rom_tables["trainer_class_names"]
    assert (t["count"], t["stride"]) == (66, 13)
    from pipeline.rom.charmap import decode_text
    base = int(t["addr"], 0)
    names = [decode_text(world.rom.bytes_at(base + i * 13, 13)) for i in range(66)]
    assert "ELITE FOUR" in names and "LEADER" in names and "CHAMPION" in names
    assert names[0x1F] == "ELITE FOUR" and names[0x20] == "LEADER" and names[0x26] == "CHAMPION"


def test_trainer_count_and_names(world):   # pret opponents.h:864 TRAINERS_COUNT 855; trainers.h:3 TRAINER_NONE has name ""
    assert len(world.trainers) == 855 == world.profile.rom_tables["trainers"]["count"]
    assert [t["id"] for t in world.trainers] == list(range(855))
    assert world.trainers[0]["name"] == ""
    assert not [t["id"] for t in world.trainers[1:] if not t["name"].strip()]
    assert not [t["id"] for t in world.trainers[1:] if not t["party"]]
    assert not [u for u in world.report.undecoded_items if u[0].startswith("trainer")], world.report.undecoded_items[:5]
    bad = [c for c in world.report.checks if not c[1]]
    assert not bad, bad


def test_trainer_keys_match_seaglass(world):
    sg = rom_dir(SEAGLASS) / "extracted" / "trainers.json"
    if not sg.exists():
        pytest.skip("Seaglass extraction absent")
    sea = json.loads(sg.read_text())
    want = set(sea[0])
    mon_all = set().union(*(set(m) for t in sea for m in t["party"]))
    mon_req = set.intersection(*(set(m) for t in sea for m in t["party"]))
    for t in world.trainers:
        assert set(t) - {"placeholder"} == want, (t["id"], set(t) ^ want)
        for m in t["party"]:
            assert mon_req <= set(m) <= mon_all, (t["id"], set(m) ^ mon_all)
            assert m["nature"] is None and m["ability"] is None and m["ability_name"] is None


# -- pret cross-check (every trainer) -------------------------------------------------------

def _defines(path: Path, prefix: str) -> dict[str, int]:
    """`#define PREFIX_X <int>` lines, plus the names of one leading `enum { PREFIX_NONE, ... }` (items.h)."""
    text = path.read_text()
    out = {m[1]: int(m[2], 0) for m in re.finditer(rf"#define ({prefix}\w+)\s+(0x[0-9a-fA-F]+|\d+)\b", text)}
    if m := re.search(r"\benum\s*\{(.*?)\n\};?", text, re.S):
        n = 0
        for tok in re.sub(r"//[^\n]*", "", m[1]).split(","):
            name, _, val = tok.partition("=")
            if name.strip().startswith(prefix):
                n = int(val, 0) if val.strip().isdigit() else out.get(val.strip(), n)
                out[name.strip()] = n
                n += 1
    return out


@pytest.fixture(scope="module")
def pret_trainers():
    """{id: {name, class, female, double, items, party: [(species, lvl, item, [moves], custom)]}} from pret's source."""
    c = PRET / "include" / "constants"
    ids, species, items, moves, classes = (_defines(c / f, p) for f, p in (
        ("opponents.h", "TRAINER_"), ("species.h", "SPECIES_"), ("items.h", "ITEM_"), ("moves.h", "MOVE_"),
        ("trainers.h", "TRAINER_CLASS_")))
    parties = {}
    text = (PRET / "src/data/trainer_parties.h").read_text()
    for m in re.finditer(r"struct TrainerMon(\w+) (sParty_\w+)\[\] = \{(.*?)\n\};", text, re.S):
        kind, name, body = m.groups()
        mons = []
        for e in re.finditer(r"\.iv = (\d+),\s*\.lvl = (\d+),\s*\.species = (\w+)(.*?)\n    \}", body, re.S):
            iv, lvl, sp, rest = e.groups()
            it = re.search(r"\.heldItem = (\w+)", rest)
            mv = re.search(r"\.moves = \{([^}]*)\}", rest)
            mons.append({"species": species[sp], "level": int(lvl), "iv": int(iv),
                         "item": items[it[1]] if it else 0,
                         "moves": [moves[x.strip()] for x in mv[1].split(",") if moves[x.strip()]] if mv else None})
        parties[name] = mons
    out = {}
    for m in re.finditer(r"\[(TRAINER_\w+)\] =\s*\{(.*?)\n    \},", (PRET / "src/data/trainers.h").read_text(), re.S):
        key, body = m.groups()
        party = re.search(r"\.party = \w+\((\w+)\)", body)
        out[ids[key]] = {
            "name": re.search(r'\.trainerName = _\("(.*?)"\)', body)[1],
            "class": classes[re.search(r"\.trainerClass = (\w+)", body)[1]],
            "female": "F_TRAINER_FEMALE" in re.search(r"\.encounterMusic_gender = (.*?),\n", body)[1],
            "double": "TRUE" in re.search(r"\.doubleBattle = (\w+)", body)[1],
            "items": [items[x] for x in re.search(r"\.items = \{(.*?)\}", body)[1].replace(" ", "").split(",") if x
                      and items[x]],
            "party": parties[party[1]] if party else []}
    return out


@needs_pret
def test_every_trainer_matches_pret(world, pret_trainers):
    assert len(pret_trainers) == 855
    for t in world.trainers:
        p = pret_trainers[t["id"]]
        where = (t["id"], p["name"])
        assert norm(t["name"]) == norm(p["name"]), where
        assert (t["class"], t["gender"] == "female", t["double"]) == (p["class"], p["female"], p["double"]), where
        assert [x["item"] for x in t["items"]] == p["items"], where
        assert len(t["party"]) == len(p["party"]), where
        for m, q in zip(t["party"], p["party"]):
            assert (m["species"], m["level"], m["item"] or 0) == (q["species"], q["level"], q["item"]), where
            if q["moves"] is not None:
                assert m["moves"] == q["moves"] and not m["computed_moves"], where
            else:
                assert m["computed_moves"], where
            assert m.get("ivs", {}).get("hp", 0) == q["iv"] * 31 // 255, where


# -- encounters ------------------------------------------------------------------------------

def header(world, map_name):
    return next(v for v in world.encounters.values() if v["map_name"] == map_name)


def test_route101_land(world):   # pret wild_encounters.json MAP_ROUTE101: land_mons rate 20
    land = header(world, "Route 101")["methods"]["land"]
    assert land["rate"] == 20
    assert [(s["species_name"], s["min"], s["max"]) for s in land["slots"]] == [
        ("WURMPLE", 2, 2), ("POOCHYENA", 2, 2), ("WURMPLE", 2, 2), ("WURMPLE", 3, 3), ("POOCHYENA", 3, 3), ("POOCHYENA", 3, 3),
        ("WURMPLE", 3, 3), ("POOCHYENA", 3, 3), ("ZIGZAGOON", 2, 2), ("ZIGZAGOON", 2, 2), ("ZIGZAGOON", 3, 3),
        ("ZIGZAGOON", 3, 3)]
    assert [s["chance"] for s in land["slots"]] == [20, 20, 10, 10, 10, 10, 5, 5, 4, 4, 1, 1]   # fields[land_mons]
    assert {s["species_name"] for s in land["slots"]} == {"WURMPLE", "POOCHYENA", "ZIGZAGOON"}
    assert set(header(world, "Route 101")["methods"]) == {"land"}      # no water, rock smash or fishing there


def test_route102_water_and_fishing(world):   # pret wild_encounters.json MAP_ROUTE102: water_mons rate 4, fishing_mons rate 30
    m = header(world, "Route 102")["methods"]
    assert m["water"]["rate"] == 4 and [(s["species_name"], s["min"], s["max"], s["chance"]) for s in m["water"]["slots"]] == [
        ("MARILL", 20, 30, 60), ("MARILL", 10, 20, 30), ("MARILL", 30, 35, 5), ("MARILL", 5, 10, 4), ("GOLDEEN", 20, 30, 1)]
    assert {k: v["rate"] for k, v in m.items() if k.endswith("rod")} == {"old_rod": 30, "good_rod": 30, "super_rod": 30}
    rod = lambda k: [(s["species_name"], s["min"], s["max"], s["chance"]) for s in m[k]["slots"]]
    assert rod("old_rod") == [("MAGIKARP", 5, 10, 70), ("GOLDEEN", 5, 10, 30)]                      # fishing slots 0-1
    assert rod("good_rod") == [("MAGIKARP", 10, 30, 60), ("GOLDEEN", 10, 30, 20), ("CORPHISH", 10, 30, 20)]   # 2-4
    assert rod("super_rod") == [("CORPHISH", 25, 30, 40), ("CORPHISH", 30, 35, 40), ("CORPHISH", 20, 25, 15),
                                ("CORPHISH", 35, 40, 4), ("CORPHISH", 40, 45, 1)]                       # 5-9
    assert "hidden" not in m and "rock_smash" not in m


def test_rock_smash_header(world):   # pret wild_encounters.json MAP_ROUTE111 has rock_smash_mons (5 slots, 60/30/5/4/1)
    rs = header(world, "Route 111")["methods"]["rock_smash"]
    assert [s["chance"] for s in rs["slots"]] == [60, 30, 5, 4, 1]


def test_header_counts(world):   # pret wild_encounters.json group gWildMonHeaders: 124 headers, 9 for MAP_ALTERING_CAVE
    t = world.profile.rom_tables["wild_headers"]
    assert (t["count"], t["stride"], t["fields"]) == (124, 20, ["land", "water", "rock_smash", "fishing"])
    assert len(world.encounters) == 116
    variants = [v for v in world.encounters.values() if "variants" in v]
    assert [v["map_name"] for v in variants] == ["Altering Cave"] and len(variants[0]["variants"]) == 9
    assert len(world.encounters) - 1 + len(variants[0]["variants"]) == 124


def test_encounter_keys_match_seaglass(world):
    sg = rom_dir(SEAGLASS) / "extracted" / "encounters.json"
    if not sg.exists():
        pytest.skip("Seaglass extraction absent")
    sea = json.loads(sg.read_text()).values()
    top = set().union(*(set(v) for v in sea))
    meth = set().union(*(set(m) for v in sea for m in v["methods"].values()))
    slot = {tuple(sorted(s)) for v in sea for m in v["methods"].values() for s in m["slots"]}
    assert len(slot) == 1
    for k, v in world.encounters.items():
        assert {"map_name", "mapsec", "methods"} <= set(v) <= top, k
        for m in v["methods"].values():
            assert {"rate", "slots"} <= set(m) <= meth, k
            assert all(tuple(sorted(s)) in slot for s in m["slots"]), k


def _pret_map_ids():
    """MAP_X -> (group, num): map_groups.json order and each map's own map.json id."""
    groups = json.loads((PRET / "data/maps/map_groups.json").read_text())
    out = {}
    for g, name in enumerate(groups["group_order"]):
        for n, m in enumerate(groups[name]):
            out[json.loads((PRET / "data/maps" / m / "map.json").read_text())["id"]] = (g, n)
    return out


@needs_pret
def test_every_header_matches_pret(world):
    species = _defines(PRET / "include/constants/species.h", "SPECIES_")
    g = json.loads((PRET / "src/data/wild_encounters.json").read_text())["wild_encounter_groups"][0]
    assert g["label"] == "gWildMonHeaders" and len(g["encounters"]) == 124
    rates = {f["type"]: f["encounter_rates"] for f in g["fields"]}
    ids, seen = _pret_map_ids(), {}
    for e in g["encounters"]:
        key = "%d.%d" % ids[e["map"]]
        methods = {}
        for field, name in (("land_mons", "land"), ("water_mons", "water"), ("rock_smash_mons", "rock_smash")):
            if field in e:
                methods[name] = (e[field]["encounter_rate"], e[field]["mons"], rates[field])
        if "fishing_mons" in e:
            fm, chances = e["fishing_mons"], rates["fishing_mons"]
            for rod, (a, b) in (("old_rod", (0, 2)), ("good_rod", (2, 5)), ("super_rod", (5, 10))):
                methods[rod] = (fm["encounter_rate"], fm["mons"][a:b], chances[a:b])
        seen.setdefault(key, []).append(methods)
    assert set(seen) == set(world.encounters)
    for key, want in seen.items():
        got = world.encounters[key]
        gv = [x["methods"] for x in got["variants"]] if "variants" in got else [got["methods"]]
        assert len(gv) == len(want), key
        for have, exp in zip(gv, want):
            assert set(have) == set(exp), (key, set(have) ^ set(exp))
            for name, (rate, mons, chances) in exp.items():
                assert have[name]["rate"] == rate, (key, name)
                assert [(s["species"], s["min"], s["max"], s["chance"]) for s in have[name]["slots"]] == \
                    [(species[m["species"]], m["min_level"], m["max_level"], c) for m, c in zip(mons, chances)], (key, name)


# -- trades ----------------------------------------------------------------------------------

def test_trades(world):   # pret src/data/trade.h:989-1050 sIngameTrades; species.h SEEDOT 298, RALTS 392, PLUSLE 353, ...
    assert [(t["species"], t["ot_id"], t["requested_species"]) for t in world.trades["trades"]] == [
        (298, 38726, 392),    # DOTS the SEEDOT from KOBE, wants RALTS
        (353, 73996, 386),    # PLUSES the PLUSLE from ROMAN, wants VOLBEAT
        (116, 46285, 395),    # SEASOR the HORSEA from SKYLAR, wants BAGON
        (52, 91481, 315)]     # MEOWOW the MEOWTH from ISIS, wants SKITTY
    assert [t["index"] for t in world.trades["trades"]] == [0, 1, 2, 3]
    assert [c for c in world.report.checks if c[0].startswith("in-game trade table")][0][1]


def test_trade_text_fields(world):   # nickname 11 bytes, OT name 8 bytes (pret trade.h; layout_pokeemerald.json trade)
    from pipeline.rom.charmap import decode_text
    from pipeline.rom.layout import load_layout
    L = load_layout(world.profile).structs["trade"]
    assert L["nickname_len"] == 11
    base = int(world.trades["addr"], 0)
    text = lambda i, off, n: decode_text(world.rom.bytes_at(base + i * L["size"] + off, n))
    assert [text(i, L["nickname"], L["nickname_len"]) for i in range(4)] == ["DOTS", "PLUSES", "SEASOR", "MEOWOW"]
    assert [text(i, L["ot_name"], 8) for i in range(4)] == ["KOBE", "ROMAN", "SKYLAR", "ISIS"]


# -- without pret symbols -----------------------------------------------------------------------

def test_tables_found_without_symbols(world, monkeypatch):
    """With sym_file_for hidden the name/value anchors find every table at the address the symbols gave."""
    import pipeline.rom.symbols as sy
    from pipeline.rom.extract.encounters import find_wild_headers_vanilla
    from pipeline.rom.extract.trades import find_ingame_trades_vanilla
    from pipeline.rom.extract.trainers import find_trainer_class_names_vanilla, find_trainers_vanilla
    from pipeline.rom.layout import load_layout

    rt, layout = world.profile.rom_tables, load_layout(world.profile)
    assert any("pret symbols" in e for e in rt["trainers"]["evidence"])            # the symbol path really ran before
    monkeypatch.setattr(sy, "sym_file_for", lambda sha1: None)
    assert sy.rom_symbols(world.rom)[1] == {}

    tr = find_trainers_vanilla(world.rom, layout)
    cn = find_trainer_class_names_vanilla(world.rom, layout, tr)
    wh = find_wild_headers_vanilla(world.rom, layout, world.ctx.data["maps"])
    tg = find_ingame_trades_vanilla(world.rom, world.profile)
    assert tr and cn and wh and "not_found" not in tg
    assert (tr["addr"], tr["stride"], tr["count"]) == (int(rt["trainers"]["addr"], 0), 40, 855)
    assert (cn["addr"], cn["stride"], cn["count"]) == (int(rt["trainer_class_names"]["addr"], 0), 13, 66)
    assert (wh["addr"], wh["stride"], wh["count"]) == (int(rt["wild_headers"]["addr"], 0), 20, 124)
    assert tg["addr"] == world.trades["addr"] and len(tg["trades"]) == 4
    for found in (tr, cn, wh, tg):
        assert not any("pret symbols" in e for e in found["evidence"]), found["evidence"]
    assert any("ROXANNE@" in e for e in tr["evidence"]) and any("ELITE FOUR@" in e for e in cn["evidence"])
    assert any("anchor" in e for e in wh["evidence"] + tg["evidence"])
