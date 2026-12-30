"""RomTables and discover_tables on a pokeemerald-expansion 1.15.2 ROM (Heart & Soul v2.0.6), read through the 1.15.2
layout and the ROM's engine patch. Expected values: .superpowers/sdd/expansion-1-15/inventory.md sections A and C."""
import argparse
import glob
from pathlib import Path

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.engine import load_engine_data
from pipeline.rom.extract.items import tm_moves
from pipeline.rom.profile import Profile
from pipeline.rom.tables import RomTables, discover_tables, from_layout, tables_json
from pipeline.world.rom_image import RomImage

HNS = "pokemon-hns-79ee6df0"
ENGINE = "pokeemerald-expansion 1.15.2"
_ROMS = glob.glob(str(rom_dir(HNS) / "rom" / "*.gba"))
needs_rom = pytest.mark.skipif(not _ROMS, reason="Heart & Soul ROM not present")


def _profile(**rom_tables):
    return Profile(HNS, "", "pokeemerald", "expansion", rom_tables=rom_tables, mechanics={"engine": ENGINE})


@pytest.fixture(scope="module")
def hns():
    rom = RomImage(Path(_ROMS[0]))
    found = discover_tables(rom, profile=_profile())
    prof = _profile(**found)
    return rom, found, RomTables(rom, prof)


def test_from_layout_only_past_1_9_3():
    assert from_layout(_profile())
    assert not from_layout(Profile("x", "", "pokeemerald", "expansion"))     # unrecorded engine: 1.9.3 constants
    assert not from_layout(Profile("x", "", "pokeemerald", "expansion",
                                   mechanics={"engine": "pokeemerald-expansion 1.9.3"}))
    assert not from_layout(Profile("x", "", "pokeemerald", "vanilla", mechanics={"engine": "pokeemerald"}))
    # a version without files (Seaglass's header reads 1.9.2) keeps the 1.9.3 reads; the doctor reports it
    assert not from_layout(Profile("x", "", "pokeemerald", "expansion",
                                   mechanics={"engine": "pokeemerald-expansion 1.9.2"}))


@needs_rom
def test_tables_found_at_inventory_addresses(hns):
    _, f, _ = hns
    got = {n: (f[n]["addr"], f[n]["stride"], f[n]["count"]) for n in f}
    assert got == {"species": ("0x087E6544", 268, 1524), "moves": ("0x087B5C68", 68, 867),
                   "abilities": ("0x08D35734", 28, 311), "items": ("0x0878EFC0", 44, 901),
                   "type_chart": ("0x08475D1C", 84, 21), "tm_moves": ("0x0878EE2C", 4, 101)}
    assert f["species"]["named"] == 1427
    # learnset / evolutions offsets from the layout (+ H&S patch), checked on structure, not on Torchic's Ember level
    assert f["species"]["fields"] == {"levelUpLearnset": 0x98, "evolutions": 0xA4}
    assert not any(e.startswith("FAILED") for e in f["species"]["evidence"])


@needs_rom
def test_species(hns):
    _, _, t = hns
    b = t.species(1)
    assert (b.name, list(b.base.values()), b.types, b.abilities, b.catch_rate) == \
        ("Bulbasaur", [45, 49, 49, 45, 65, 65], (13, 4), (65, 0, 34), 45)
    assert t.ability(1).name == "Stench"


@needs_rom
def test_moves(hns):
    _, _, t = hns
    p = t.move(1)
    assert (p.name, p.type, p.category, p.power, p.accuracy, p.pp, p.effect_name) == \
        ("Pound", 1, 0, 40, 100, 35, "EFFECT_HIT")
    assert (p.target, p.target_name) == (1, "TARGET_SELECTED") and p.flags == {"contact"}
    assert t.move(2).crit_stage == 1                                          # Karate Chop
    m = {n: t.move(t.move_id(n)) for n in ("Quick Attack", "Double Kick", "Earthquake", "Hyper Voice", "Ember")}
    assert m["Quick Attack"].priority == 1 and m["Double Kick"].strike_count == 2
    assert (m["Earthquake"].target_name, "damages_underground" in m["Earthquake"].flags) == ("TARGET_FOES_AND_ALLY", True)
    assert {"sound", "ignores_substitute"} <= m["Hyper Voice"].flags and m["Hyper Voice"].target_name == "TARGET_BOTH"
    burn = load_engine_data("move_effect_ids", t.profile)["ids"]["MOVE_EFFECT_BURN"]
    assert m["Ember"].secondary == [{"effect": burn, "chance": 10, "self": False}]
    banned = {n for n in ("Explosion", "Self-Destruct", "Misty Explosion", "Mind Blown", "Memento", "Final Gambit",
                          "Steel Beam", "Tackle") if "damp_banned" in t.move(t.move_id(n)).flags}
    assert banned == {"Explosion", "Self-Destruct", "Misty Explosion", "Mind Blown"}     # hns moves_info.h .dampBanned


@needs_rom
def test_items(hns):
    rom, _, t = hns
    it = {n: t.item(t.item_id(n)) for n in ("Poké Ball", "Potion", "Oran Berry", "Old Rod", "Leftovers",
                                             "Master Ball", "Tm01")}
    assert it["Poké Ball"].id == 1 and it["Potion"].id == 28 and it["Tm01"].id == 582
    # pocket as stored: H&S has 6 pockets (ITEMS 0, MEDICINE 1, POKE_BALLS 2, TM_HM 3, BERRIES 4, KEY_ITEMS 5)
    assert [it[n].pocket for n in ("Poké Ball", "Potion", "Oran Berry", "Old Rod", "Tm01")] == [2, 1, 4, 5, 3]
    assert (it["Leftovers"].hold_effect, it["Leftovers"].hold_param) == (41, 10)
    assert (it["Master Ball"].price, it["Master Ball"].battle_usage) == (0, 8)
    assert it["Old Rod"].importance == 1
    assert t.move(tm_moves(rom, t)[582]).name == "Focus Punch"


@needs_rom
def test_learnsets_and_evolutions(hns):
    _, _, t = hns
    mv = {n: t.move_id(n) for n in ("Tackle", "Growl", "Ember")}
    assert t.learnset(1)[:2] == [(1, mv["Tackle"]), (3, mv["Growl"])]
    torchic = next(i for i in range(1, 400) if t.species(i).name == "Torchic")
    assert (5, mv["Ember"]) in t.learnset(torchic)                            # H&S: Ember at 5, not 6
    assert t.evolutions(1) == [{"method": 1, "param": 16, "target": 2, "conditions": []}]   # EVO_LEVEL is 1
    wurmple = next(i for i in range(1, 400) if t.species(i).name == "Wurmple")
    assert [e["conditions"][0]["condition"] for e in t.evolutions(wurmple)] == \
        ["IF_PID_UPPER_MODULO_10_GT", "IF_PID_UPPER_MODULO_10_LT"]
    eevee = t.evolutions(133)
    assert {"condition": "IF_MIN_FRIENDSHIP", "args": [220, 0, 0]} in eevee[-1]["conditions"]


@needs_rom
def test_type_chart_and_json(hns):
    rom, _, t = hns
    assert t.type_chart_diff_vs_gen9() == []
    j = tables_json(rom, t.profile)
    assert len(j["species"]) == 1427 and next(i for i in j["items"] if i["id"] == 582)["tm_move"] == "Focus Punch"


@needs_rom
def test_cli_tables_records_engine_and_reads_through_the_layout(tmp_path, monkeypatch, capsys):
    import pipeline.cli as cli
    import pipeline.rom.profile as pr
    prof = Profile(HNS, "", "pokeemerald", "expansion")           # fresh onboarding: no engine recorded yet
    monkeypatch.setattr(cli, "rom_dir", lambda i: Path(_ROMS[0]).parent.parent)
    monkeypatch.setattr(pr, "load_profile", lambda i: prof)
    monkeypatch.setattr(pr, "save_profile", lambda p: None)
    assert cli.cmd_tables(argparse.Namespace(rom_id=HNS)) == 0
    assert prof.mechanics["engine"] == ENGINE
    assert prof.rom_tables["items"]["addr"] == "0x0878EFC0" and "tm_moves" in prof.rom_tables
    assert "type chart differs from Gen 9 in 0 cell(s)" in capsys.readouterr().out


@needs_rom
def test_failed_species_field_check_makes_reads_raise(hns):
    import copy
    from pipeline.cli import _merge_table
    from pipeline.rom.tables import TablesError, _layout_species_fields
    rom, found, _ = hns
    bad = copy.deepcopy(found)
    bad["moves"]["count"] = 2                         # every learnset move now out of range: the check fails
    del bad["species"]["fields"]
    _layout_species_fields(rom, bad, _profile())
    assert bad["species"]["evidence"][-1].startswith("FAILED")
    # a rerun that fails drops the offsets an earlier run recorded
    merged = _merge_table(found["species"], bad["species"])
    assert "levelUpLearnset" not in merged["fields"] and "evolutions" not in merged["fields"]
    t = RomTables(rom, _profile(**{**found, "species": merged}))
    with pytest.raises(TablesError):
        t.learnset(1)
    with pytest.raises(TablesError):
        t.evolutions(1)


@needs_rom
def test_missing_tm_table_is_reported(tmp_path, monkeypatch, capsys):
    import pipeline.cli as cli
    import pipeline.rom.profile as pr
    import pipeline.rom.tables as tb
    monkeypatch.setattr(tb, "_layout_tm_moves", lambda *a: {})
    prof = Profile(HNS, "", "pokeemerald", "expansion")
    monkeypatch.setattr(cli, "rom_dir", lambda i: Path(_ROMS[0]).parent.parent)
    monkeypatch.setattr(pr, "load_profile", lambda i: prof)
    monkeypatch.setattr(pr, "save_profile", lambda p: None)
    assert cli.cmd_tables(argparse.Namespace(rom_id=HNS)) == 1
    assert "NOT FOUND: tm_moves" in capsys.readouterr().err
    assert prof.rom_tables["items"]["evidence"][-1].startswith("FAILED tm_moves")


@needs_rom
def test_move_target_outside_the_enum_is_unread(hns, monkeypatch):
    """A raw target value the layout's MoveTarget enum lacks reads as UNREAD_TARGET, never as 1.9.3 bits (fix round 1)."""
    from pipeline.rom.tables import UNREAD_TARGET
    rom, _, t = hns
    fresh = RomTables(rom, t.profile)
    targets = {k: v for k, v in fresh._L["move"]["targets"].items() if k != "TARGET_SELECTED"}
    monkeypatch.setitem(fresh._L["move"], "targets", targets)
    p = fresh.move(1)                                                         # Pound: raw 1, SELECTED dropped
    assert (p.target, p.target_name) == (1, UNREAD_TARGET)


@needs_rom
def test_merged_1_15_2_effects_read_as_the_play_code_s_names(hns):
    """D-538: the 1.15.2 effects that merged 1.9.3 ones read by MoveInfo.argument (hns src/data/moves_info.h), so
    Thunder Wave works or not by the type chart, and Super Fang halves the target's HP."""
    from pipeline.battle import mechanics
    from pipeline.battle.preview import damage_bound
    from tests import test_preview as tp
    _, _, t = hns
    got = {n: t.move(t.move_id(n)).effect_name for n in (
        "Thunder Wave", "Sleep Powder", "Toxic", "Will-O-Wisp", "Poison Powder", "Super Fang", "Counter",
        "Mirror Coat", "Metal Burst", "Explosion", "Self-Destruct", "Struggle", "Tackle", "Misty Explosion")}
    assert got == {"Thunder Wave": "EFFECT_PARALYZE", "Sleep Powder": "EFFECT_SLEEP", "Toxic": "EFFECT_TOXIC",
                   "Will-O-Wisp": "EFFECT_WILL_O_WISP", "Poison Powder": "EFFECT_POISON",
                   "Super Fang": "EFFECT_SUPER_FANG", "Counter": "EFFECT_COUNTER", "Mirror Coat": "EFFECT_MIRROR_COAT",
                   "Metal Burst": "EFFECT_METAL_BURST", "Explosion": "EFFECT_EXPLOSION",
                   "Self-Destruct": "EFFECT_EXPLOSION", "Struggle": "EFFECT_RECOIL_HP_25", "Tackle": "EFFECT_HIT",
                   "Misty Explosion": "EFFECT_TERRAIN_BOOST"}
    rules = mechanics.rules_for(Profile(HNS, "", "pokeemerald", "expansion", mechanics={"engine": ENGINE}))
    tw = t.move(t.move_id("Thunder Wave"))
    assert mechanics.status_move_check(tp.bmon(1), tp.bmon(3), tw, {}, rules)["works"] is True
    assert mechanics.status_move_check(tp.bmon(1), tp.bmon(3, types=["Ground"]), tw, {}, rules,
                                       chart=tp.T.type_chart())["works"] is False
    sf = damage_bound({"effect_name": t.move(t.move_id("Super Fang")).effect_name}, tp.bmon(1), tp.bmon(3, hp=30))
    assert (sf["minPct"], sf["maxPct"]) == (37.5, 37.5)
