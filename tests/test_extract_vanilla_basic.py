"""M6 Task 5: species, items and learnsets extracted from the vanilla Emerald ROM (a temp copy of its rom dir).

Expected values are pret/pokeemerald @ acea1ac (.scratch/pret/pokeemerald), file and line cited per assertion.
"""
import json
import re
import shutil

import pytest

from pipeline.paths import rom_dir

EMERALD = "emerald-us-f3ae0881"
SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILES = sorted((rom_dir(EMERALD) / "rom").glob("*.gba"))
pytestmark = pytest.mark.skipif(not ROM_FILES, reason="Emerald ROM not present")
DATA = rom_dir(EMERALD).parent.parent / "pipeline" / "rom" / "data"
norm = lambda s: re.sub(r"[^A-Z0-9]", "", s.upper())   # ROM text drops underscores/hyphens: SOLAR_BEAM -> SOLARBEAM


@pytest.fixture(scope="module")
def ext(tmp_path_factory):
    """Run the tables command and the species, items and learnsets steps against a temp copy of the rom dir."""
    import pipeline.cli as cli
    import pipeline.rom.extract as ex
    import pipeline.rom.extract.output as out
    import pipeline.rom.profile as pm
    from pipeline.rom.extract.items import step_items
    from pipeline.rom.extract.learnsets import step_learnsets
    from pipeline.rom.extract.output import Report
    from pipeline.rom.extract.species import step_species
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
        tables = RomTables(rom, profile)
        ctx = ex.ExtractCtx(EMERALD, rom, profile, tables, Report())
        for step in (step_species, step_items, step_learnsets):
            step(ctx)
        read = lambda n: json.loads((tmp / "extracted" / f"{n}.json").read_text())
        yield type("E", (), {"species": read("species"), "items": read("items"), "learnsets": read("learnsets"),
                             "tables": tables, "report": ctx.report})
    finally:
        mp.undo()


def by_name(d, name):
    return next(v for v in d.values() if v["name"] == name)


def test_treecko(ext):   # pret species_info.h:7619-7631 (stats, catchRate 45, expYield 65); growth Medium Slow
    t = ext.species["277"]
    assert t["name"] == "TREECKO"
    assert t["base"] == {"hp": 40, "atk": 45, "def": 35, "spa": 65, "spd": 55, "spe": 70}
    assert t["exp_yield"] == 65 and t["growth_rate"] == "medium_slow" and t["catch_rate"] == 45
    assert [(e["target_name"], e["method_name"], e["param"]) for e in t["evolutions"]] == [("GROVYLE", "LEVEL", 16)]


def test_species_keys_match_seaglass_except_hidden_ability(ext):
    sg = rom_dir(SEAGLASS) / "extracted" / "species.json"
    if not sg.exists():
        pytest.skip("Seaglass extraction absent")
    want = set(next(iter(json.loads(sg.read_text()).values())))
    for sid, v in ext.species.items():
        assert set(v) | {"hidden_ability"} >= want and set(v) <= want, (sid, set(v) ^ want)


def test_items(ext):   # pret items.h: POTION price 300, LEFTOVERS holdEffect HOLD_EFFECT_LEFTOVERS, TM01 = MOVE_FOCUS_PUNCH
    potion, left, tm01 = (by_name(ext.items, n) for n in ("POTION", "LEFTOVERS", "TM01"))
    assert potion["price"] == 300 and potion["pocket"] == "Items"
    assert left["hold_effect_name"] == "LEFTOVERS" and left["hold_effect"] == 43   # hold_effects.h:47
    assert tm01["tm_move_name"] == "FOCUS PUNCH"
    assert by_name(ext.items, "HM08")["tm_move_name"] == "DIVE"


def test_treecko_level_up(ext):   # pret level_up_learnsets.h:3572-3584
    lv = ext.learnsets["277"]["level_up"]
    assert [(a, c) for a, _, c in lv] == [(1, "POUND"), (1, "LEER"), (6, "ABSORB"), (11, "QUICK ATTACK"), (16, "PURSUIT"),
                                          (21, "SCREECH"), (26, "MEGA DRAIN"), (31, "AGILITY"), (36, "SLAM"),
                                          (41, "DETECT"), (46, "GIGA DRAIN")]


def test_pikachu_teachables(ext):
    # pret tmhm_learnsets.h:522-543 and tutor_learnsets.h:329-348
    tm = "FOCUS_PUNCH TOXIC HIDDEN_POWER LIGHT_SCREEN PROTECT RAIN_DANCE FRUSTRATION IRON_TAIL THUNDERBOLT THUNDER " \
         "RETURN DIG BRICK_BREAK DOUBLE_TEAM SHOCK_WAVE FACADE SECRET_POWER REST ATTRACT STRENGTH FLASH ROCK_SMASH"
    tutor = "MEGA_PUNCH MEGA_KICK BODY_SLAM DOUBLE_EDGE COUNTER SEISMIC_TOSS MIMIC THUNDER_WAVE SUBSTITUTE " \
            "DYNAMIC_PUNCH ROLLOUT SNORE ENDURE MUD_SLAP SWAGGER SLEEP_TALK SWIFT DEFENSE_CURL THUNDER_PUNCH"
    pk = by_name(ext.learnsets, "PIKACHU")
    mv = ext.tables.move
    assert {norm(mv(m).name) for m in pk["tm"]} == {norm(x) for x in tm.split()}
    assert {norm(mv(m).name) for m in pk["tutor"]} == {norm(x) for x in tutor.split()}
    assert pk["teachable"] == pk["tm"] + pk["tutor"]


def test_evolutions(ext):   # pret evolution.h:5 (Charmander, EVO_LEVEL 16) and :18 (Pikachu, EVO_ITEM ITEM_THUNDER_STONE)
    ch = by_name(ext.species, "CHARMANDER")["evolutions"]
    assert [(e["method_name"], e["param"], e["target_name"]) for e in ch] == [("LEVEL", 16, "CHARMELEON")]
    pk = by_name(ext.species, "PIKACHU")["evolutions"]
    assert [(e["method_name"], e["target_name"]) for e in pk] == [("ITEM", "RAICHU")]
    assert ext.tables.item(pk[0]["param"]).name == "THUNDERSTONE"


@pytest.mark.parametrize("fname, key, first, last", [
    ("hold_effects", "hold_effects", ("HOLD_EFFECT_NONE", 0), ("HOLD_EFFECT_STICK", 66)),             # hold_effects.h:4, :70
    ("evolution_methods", "methods", ("EVO_FRIENDSHIP", 1), ("EVO_BEAUTY", 15)),                      # constants/pokemon.h:241, :255
    ("move_effects", "effects", ("EFFECT_HIT", 0), ("EFFECT_CAMOUFLAGE", 213)),                       # battle_move_effects.h:4, :217
])
def test_vanilla_constant_files(fname, key, first, last):
    d = json.loads((DATA / f"pokeemerald_{fname}.json").read_text())[key]
    items = list(d.items())
    assert items[0] == first and items[-1] == last


def test_vanilla_move_effects(ext):   # pret battle_moves.h:679 MOVE_EMBER, :692 MOVE_FLAMETHROWER: EFFECT_BURN_HIT
    ember = ext.tables.move(52)
    assert ember.name == "EMBER" and ember.effect_name == "EFFECT_BURN_HIT"
    assert ext.tables.move(53).name == "FLAMETHROWER" and ext.tables.move(53).effect_name == "EFFECT_BURN_HIT"


def test_species_drop_placeholders(ext):   # pret species.h:257-281 SPECIES_OLD_UNOWN_B..: ids 252-276 are unused slots named "?"
    assert not [v for v in ext.species.values() if v["name"].strip("?") == ""]
    assert len(ext.species) == 386 and not any(str(i) in ext.species for i in range(252, 277))
    assert "251" in ext.species and "277" in ext.species     # Celebi, Treecko: the ids around the gap stay


def test_extract_checks_pass(ext):
    # Gen 3 has no Exp. Candy: the step must not record its check on vanilla (no failure to skip around)
    assert not [c for c in ext.report.checks if not c[1]], [c for c in ext.report.checks if not c[1]]
    assert not [c for c in ext.report.checks if c[0].startswith("Exp. Candy")]


def test_exp_candy_check_still_recorded_on_expansion(tmp_path, monkeypatch):
    """A Seaglass-shaped (non-vanilla) ctx: step_items still records the Exp. Candy check (stubbed finders, no ROM)."""
    from types import SimpleNamespace

    import pipeline.rom.extract.battle_facts as bf
    import pipeline.rom.extract.items as it
    import pipeline.rom.extract.output as out
    import pipeline.rom.profile as pm
    from pipeline.rom.extract.output import Report

    monkeypatch.setattr(it, "find_item_fields", lambda rom, t: ({"price": -0x14}, ["stub"], []))
    monkeypatch.setattr(it, "find_exp_share", lambda rom, t: {"kind": "key", "flag": 1, "evidence": []})
    monkeypatch.setattr(it, "find_field_poison", lambda rom: {"kind": "hp1", "evidence": []})
    monkeypatch.setattr(it, "decode_items", lambda ctx, fields, sources: {})
    monkeypatch.setattr(bf, "record_exp_candy", lambda mech, rom, items: {"values": [], "evidence": ["none"]})
    monkeypatch.setattr(out, "write_json", lambda *a: None)
    monkeypatch.setattr(pm, "save_profile", lambda p: None)
    ctx = SimpleNamespace(rom=None, rom_id="x", report=Report(), data={"areas": [], "script_events": []},
                          profile=SimpleNamespace(rom_tables={"items": {}}, mechanics={}),
                          tables=SimpleNamespace(vanilla=False, _cache={}))
    it.step_items(ctx)
    assert [c[:2] for c in ctx.report.checks if c[0].startswith("Exp. Candy")] == \
        [("Exp. Candy exp table known (ROM, or a measured one kept)", False)]


def test_vanilla_missing_required_table_exits_nonzero(tmp_path, monkeypatch, capsys):
    """A required table the vanilla finders miss must fail the command (scripts/items/gifts would be incomplete)."""
    import pipeline.rom.extract as ex
    import pipeline.rom.extract.output as out
    import pipeline.rom.profile as pm

    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / ROM_FILES[0].name).symlink_to(ROM_FILES[0].resolve())
    shutil.copy(rom_dir(EMERALD) / "profile.json", tmp_path / "profile.json")
    for mod in (ex, out, pm):
        monkeypatch.setattr(mod, "rom_dir", lambda i: tmp_path)
    profile = pm.load_profile(EMERALD)
    profile.rom_tables.pop("std_scripts", None)
    pm.save_profile(profile)
    real = ex._vanilla_finders
    monkeypatch.setattr(ex, "_vanilla_finders",
                        lambda p: {**real(p), "std_scripts": lambda rom: {"not_found": "forced miss"}})
    monkeypatch.setattr(ex, "STEPS", {})    # only the exit status is under test, not the steps
    assert ex.run_extract(EMERALD, None) == 1
    assert "std_scripts" in capsys.readouterr().err
