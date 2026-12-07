"""`nuz extract` part 1 on a pokeemerald-expansion 1.15.2 ROM (Heart & Soul v2.0.6): species, items, learnsets and
evolutions in Seaglass's keys, plus `conditions` and the ROM's 6 pockets (D-406). Run on a temp copy of the rom dir.
Expected values: .superpowers/sdd/expansion-1-15/inventory.md and the hns source (.scratch/hns)."""
import json
import shutil

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.tables import POCKET_NAMES, layout_pocket_names

HNS = "pokemon-hns-79ee6df0"
ROM_FILES = sorted((rom_dir(HNS) / "rom").glob("*.gba"))
needs_rom = pytest.mark.skipif(not ROM_FILES, reason="Heart & Soul ROM not present")
# the steps owned by later tasks (trainers, encounters, scripts: Tasks 5 and 6; move targets: Task 9)
LATER = {"maps", "trainers", "scripts", "story", "battle_facts", "reach"}


@pytest.fixture(scope="module")
def ext(tmp_path_factory):
    import pipeline.cli as cli
    import pipeline.rom.engine as eng
    import pipeline.rom.extract as ex
    import pipeline.rom.extract.output as out
    import pipeline.rom.profile as pm
    from pipeline.rom.profile import Profile
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage

    tmp = tmp_path_factory.mktemp("hns")
    (tmp / "rom").mkdir()
    (tmp / "rom" / ROM_FILES[0].name).symlink_to(ROM_FILES[0].resolve())
    shutil.copy(rom_dir(HNS) / "engine_patch.json", tmp / "engine_patch.json")
    mp = pytest.MonkeyPatch()
    for mod in (cli, eng, ex, out, pm):
        mp.setattr(mod, "rom_dir", lambda i: tmp)
    try:
        pm.save_profile(Profile(HNS, "", "pokeemerald", "expansion"))     # as `nuz onboard` leaves it
        assert cli.cmd_tables(type("A", (), {"rom_id": HNS, "json": False})()) == 0
        rc = ex.run_extract(HNS, None)
        t = RomTables(RomImage(tmp / "rom" / ROM_FILES[0].name), pm.load_profile(HNS))
        read = lambda n: json.loads((tmp / "extracted" / f"{n}.json").read_text())   # noqa: E731
        yield type("E", (), {"rc": rc, "species": read("species"), "items": read("items"),
                             "learnsets": read("learnsets"), "pound": t.move(t.move_id("Pound")),
                             "report": (tmp / "extracted" / "extraction_report.md").read_text()})
    finally:
        mp.undo()


def by_name(d, name):
    return next(v for v in d.values() if v["name"] == name)


def test_pocket_names_from_the_layout_enum():
    # H&S's merged pockets (layout + engine patch): the shared enums keep Seaglass's names, a new one its enum name
    got = layout_pocket_names({"POCKET_ITEMS": 0, "POCKET_MEDICINE": 1, "POCKET_POKE_BALLS": 2, "POCKET_TM_HM": 3,
                               "POCKET_BERRIES": 4, "POCKET_KEY_ITEMS": 5})
    assert got == {0: "Items", 1: "Medicine", 2: "Poké Balls", 3: "TM/HM", 4: "Berries", 5: "Key Items"}
    assert set(got.values()) - {"Medicine"} == set(POCKET_NAMES.values())


@needs_rom
def test_runs_past_missing_tables_and_only_later_steps_fail(ext):
    assert ext.rc == 1                                    # missing tables (trainers, ...) still fail the run
    failed = {line.split("step ")[1].split(" ran")[0] for line in ext.report.splitlines()
              if line.startswith("- FAIL step ")}
    assert failed <= LATER
    for step in ("species", "items", "learnsets"):
        assert f"step {step} ran" not in ext.report


@needs_rom
def test_species(ext):
    b = ext.species["1"]
    assert b["name"] == "Bulbasaur" and b["types"] == ["Grass", "Poison"]
    assert b["base"] == {"hp": 45, "atk": 49, "def": 49, "spa": 65, "spd": 65, "spe": 45}
    assert {by_name(ext.species, n)["name"] for n in ("Cyndaquil", "Totodile", "Chikorita")} == \
        {"Cyndaquil", "Totodile", "Chikorita"}
    assert len(ext.species) == 1427                       # every named id (forms included), as on Seaglass
    assert set(b) == {"name", "types", "base", "abilities", "hidden_ability", "catch_rate", "growth_rate",
                      "exp_yield", "family", "evolutions"}
    assert b["growth_rate"] == "medium_slow" and b["exp_yield"] == 64
    # 1.15.2 method ids (EVO_LEVEL 1, EVO_ITEM 3), and the conditions by name
    assert b["evolutions"] == [{"method": 1, "method_name": "LEVEL", "param": 16, "target": 2,
                                "target_name": "Ivysaur", "conditions": []}]
    assert {e["method_name"] for e in by_name(ext.species, "Eevee")["evolutions"]} >= {"ITEM"}
    wurmple = by_name(ext.species, "Wurmple")["evolutions"]
    assert [e["conditions"][0]["condition"] for e in wurmple] == ["IF_PID_UPPER_MODULO_10_GT",
                                                                  "IF_PID_UPPER_MODULO_10_LT"]


@needs_rom
def test_items(ext):
    left = by_name(ext.items, "Leftovers")
    assert left["hold_effect"] == 41 and left["hold_effect_name"] == "LEFTOVERS" and left["hold_param"] == 10
    tm01 = by_name(ext.items, "Tm01")
    assert tm01["id"] == 582 and tm01["pocket"] == "TM/HM" and tm01["tm_move_name"] == "Focus Punch"
    names = ("Poké Ball", "Potion", "Oran Berry", "Old Rod", "Leftovers")
    pockets = {n: by_name(ext.items, n)["pocket"] for n in names}
    assert pockets == {"Poké Ball": "Poké Balls", "Potion": "Medicine", "Oran Berry": "Berries",
                       "Old Rod": "Key Items", "Leftovers": "Items"}
    assert by_name(ext.items, "Potion")["effect"] == {"heal_hp": 20}
    assert by_name(ext.items, "Master Ball")["price"] == 0 and by_name(ext.items, "Master Ball")["battle_usage"] == 8
    assert "- FAIL item" not in ext.report


@needs_rom
def test_learnsets_and_moves(ext):
    b = ext.learnsets["1"]
    assert b["level_up"][:2] == [[1, 33, "Tackle"], [3, 45, "Growl"]]
    assert b["tm"] and b["evolutions"][0]["conditions"] == []
    assert "PASS teachableLearnset @0x9c is the layout's" in ext.report
    p = ext.pound
    assert (p.power, p.accuracy, p.pp, p.effect_name, p.target_name) == (40, 100, 35, "EFFECT_HIT", "TARGET_SELECTED")
    # battle_facts' move field anchors (Pound among them) hold; only its target check waits for Task 9
    assert "PASS MoveInfo power/type/category/pp/priority offsets" in ext.report
