"""`nuz extract` part 2 on a pokeemerald-expansion 1.15.2 ROM (Heart & Soul v2.0.6): trainers (Normal row of the
difficulty table), trainer classes, region-map names, wild encounters by time of day and the in-game trades (D-407).
Run on a temp copy of the rom dir with the ROM's anchors.json. Expected values: the hns source (.scratch/hns)."""
import json
import shutil
import struct

import pytest

from pipeline.paths import rom_dir

HNS = "pokemon-hns-79ee6df0"
ROM_FILES = sorted((rom_dir(HNS) / "rom").glob("*.gba"))
needs_rom = pytest.mark.skipif(not ROM_FILES, reason="Heart & Soul ROM not present")
TIMES = {"morning", "day", "evening", "night"}


@pytest.fixture(scope="module")
def ext(tmp_path_factory):
    import pipeline.cli as cli
    import pipeline.rom.engine as eng
    import pipeline.rom.extract as ex
    import pipeline.rom.extract.output as out
    import pipeline.rom.profile as pm
    from pipeline.rom.extract.output import Report
    from pipeline.rom.extract.trainers import decode_trainers
    from pipeline.rom.layout import load_layout
    from pipeline.rom.profile import Profile
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import ROM_BASE, RomImage

    tmp = tmp_path_factory.mktemp("hns")
    (tmp / "rom").mkdir()
    (tmp / "rom" / ROM_FILES[0].name).symlink_to(ROM_FILES[0].resolve())
    for f in ("engine_patch.json", "anchors.json"):
        shutil.copy(rom_dir(HNS) / f, tmp / f)
    mp = pytest.MonkeyPatch()
    for mod in (cli, eng, ex, out, pm):
        mp.setattr(mod, "rom_dir", lambda i: tmp)
    try:
        pm.save_profile(Profile(HNS, "", "pokeemerald", "expansion"))     # as `nuz onboard` leaves it
        assert cli.cmd_tables(type("A", (), {"rom_id": HNS, "json": False})()) == 0
        rc = ex.run_extract(HNS, None)
        prof = pm.load_profile(HNS)
        read = lambda n: json.loads((tmp / "extracted" / f"{n}.json").read_text())   # noqa: E731
        # in memory: Falkner's Normal entry copied into the Hard row, to see a filled difficulty row decoded
        rom = RomImage(tmp / "rom" / ROM_FILES[0].name)
        T, t = load_layout(prof).structs["trainer"], prof.rom_tables["trainers"]
        a = int(t["addr"], 0) + 402 * t["stride"] - ROM_BASE
        data = bytearray(rom.bytes_at(ROM_BASE, len(rom)))
        h = a + T["count"] * t["stride"]
        data[h:h + t["stride"]] = data[a:a + t["stride"]]
        hard = RomImage.from_bytes(data)
        ctx = ex.ExtractCtx(HNS, hard, prof, RomTables(hard, prof), Report())
        yield type("E", (), {"rc": rc, "trainers": read("trainers"), "encounters": read("encounters"),
                             "maps": read("maps"), "profile": prof, "rom": rom, "hard": decode_trainers(ctx),
                             "report": (tmp / "extracted" / "extraction_report.md").read_text()})
    finally:
        mp.undo()


@needs_rom
def test_tables_found_and_anchor_checks_pass(ext):
    rt = ext.profile.rom_tables
    for n in ("region_map_names", "trainers", "trainer_class_names", "wild_headers"):
        assert n in rt, n
    assert (rt["trainers"]["stride"], rt["trainers"]["count"]) == (52, 653)            # TRAINERS_COUNT_HNS
    assert (rt["trainer_class_names"]["stride"], rt["trainer_class_names"]["count"]) == (16, 172)
    assert rt["wild_headers"]["stride"] == 84 and rt["wild_headers"]["times"] == ["morning", "day", "evening", "night"]
    for check in ("map anchor New Bark Town", "map anchor Route 29", "trainer anchor Falkner is a Leader with a party",
                  "Route 29 land has Pidgey and Sentret", "Route 29 land chances sum to 100"):
        assert f"- PASS {check}" in ext.report, check


@needs_rom
def test_region_map_names_start_at_mapsec_0(ext):
    # IS_HNS mapsec ids start at 1 (region_map_sections.constants.json.txt): New Bark Town is MAPSEC 63
    rn = ext.profile.rom_tables["region_map_names"]
    assert rn["count"] == 125
    assert {m["mapsec_name"] for m in ext.maps if m["mapsec"] == 63} == {"New Bark Town"}


@needs_rom
def test_falkner(ext):
    f = ext.trainers[402]
    assert (f["name"], f["class_name"], f["double"]) == ("Falkner", "Leader", False)
    assert [(m["species_name"], m["level"], m["item_name"]) for m in f["party"]] == \
        [("Pidgey", 8, None), ("Noctowl", 11, "Sitrus Berry")]
    assert len(ext.trainers) == 653 and isinstance(f["ai_flags"], int)
    assert ext.trainers[389]["double"] is True                     # AMY&MAY: battleType DOUBLES


@needs_rom
def test_difficulty_only_where_a_row_is_filled(ext):
    assert not any("difficulty" in t for t in ext.trainers)        # H&S fills only the Normal row
    got = {t["id"]: t["difficulty"] for t in ext.hard if "difficulty" in t}
    assert list(got) == [402] and list(got[402]) == ["hard"]
    assert [m["species_name"] for m in got[402]["hard"]["party"]] == ["Pidgey", "Noctowl"]


@needs_rom
def test_route_29_by_time(ext):
    land = next(v for v in ext.encounters.values() if v["map_name"] == "Route 29")["methods"]["land"]
    assert {s["time"] for s in land["slots"]} <= TIMES and set(land["rates"]) <= TIMES
    day = [s for s in land["slots"] if s["time"] == "day"]
    share: dict = {}
    for s in day:
        share[s["species_name"]] = share.get(s["species_name"], 0) + s["chance"]
    assert share == {"Pidgey": 50, "Sentret": 25, "Hoppip": 16, "Rattata": 5, "Hoothoot": 4}
    assert min(s["min"] for s in day) == 2 and max(s["max"] for s in day) == 3


@needs_rom
def test_every_slot_tagged_with_a_time(ext):
    for v in ext.encounters.values():
        for ms in [v["methods"], *(x["methods"] for x in v.get("variants", []))]:
            for m in ms.values():
                assert "rate" not in m and set(m["rates"]) <= TIMES
                assert all(s["time"] in m["rates"] for s in m["slots"])


@needs_rom
def test_in_game_trades_layout_with_gift_entries(ext):
    from pipeline.rom.charmap import encode_text
    from pipeline.rom.extract.trades import _entries
    from pipeline.world.rom_image import ROM_BASE
    data = ext.rom.bytes_at(ROM_BASE, len(ext.rom))
    dots = encode_text("DOTS")                                     # sIngameTrades[0]: DOTS the Seedot from KOBE
    i = data.find(dots)
    while i % 4 or struct.unpack_from("<H", data, i + 14)[0] != 273:
        i = data.find(dots, i + 1)
    t = ROM_BASE + i
    n = ext.profile.rom_tables["species"]["count"]
    first = _entries(ext.rom, t, n)[0]
    assert (first["species"], first["ot_id"], first["requested_species"]) == (273, 38726, 280)
    assert len(_entries(ext.rom, t, n)) == 12                      # entry 12 (RUSTY the Steelix) requests SPECIES_NONE
    got = _entries(ext.rom, t, n, gifts=True)
    assert len(got) == 25 and got[12]["requested_species"] == 0
    assert struct.unpack_from("<H", data, t - ROM_BASE + 12 * 60 + 14)[0] == 208     # Steelix at species +0x0E
