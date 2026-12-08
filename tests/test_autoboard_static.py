import json
from pathlib import Path

import pytest

from pipeline import paths
from pipeline.autoboard import agent, driver
from pipeline.launch import launch
from pipeline.rom.identify import identify
from pipeline.rom.onboard import rom_id_for
from pipeline.rom.profile import load_profile

GBA = Path.home() / "Documents" / "Games" / "GBA"
EMERALD = GBA / "1986 - Pokemon Emerald (U)(TrashMan).gba"
FIRERED = GBA / "1636 - Pokemon Fire Red (U)(Squirrels).gba"
HNS = GBA / "Pokémon Heart and Soul (v2.0.6).gba"


def need(rom: Path) -> Path:
    if not rom.exists():
        pytest.skip(f"local ROM missing: {rom}")
    return rom


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch, real_active_run):
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(agent, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(launch, "SESSION", tmp_path / "session.json")


def test_emerald_picks_vanilla_and_extracts():
    rom = need(EMERALD)
    assert driver.run(rom, until="static") == 0
    rom_id = rom_id_for(identify(rom))
    assert load_profile(rom_id).layout == "vanilla"
    assert (paths.ROMS / rom_id / "extracted" / "trainers.json").exists()


def test_hns_takes_the_engine_from_the_header(monkeypatch):
    """Heart & Soul (expansion 1.15.2): the RHH header picks the 1.15.2 layout; strides against 1.9.3 would not match."""
    rom = need(HNS)
    monkeypatch.setattr(driver, "run_extract", lambda rom_id, only: 0)
    d = paths.ROMS / rom_id_for(identify(rom))
    d.mkdir(parents=True)          # the hack's struct changes (SpeciesInfo 268 bytes): a per-ROM file, as by hand
    (d / "engine_patch.json").write_text((paths.REPO / "roms" / d.name / "engine_patch.json").read_text())
    assert driver.run(rom, until="static") == 0
    from pipeline.autoboard.state import State
    rom_id = rom_id_for(identify(rom))
    prof = load_profile(rom_id)
    assert prof.layout == "expansion" and prof.mechanics.get("engine") == "pokeemerald-expansion 1.15.2"
    assert "engine pokeemerald-expansion 1.15.2 from the ROM header" in "\n".join(State.load(rom_id).notes)


def test_hns_without_its_engine_patch_stops_and_says_why(monkeypatch):
    rom = need(HNS)
    monkeypatch.setattr(driver, "run_extract", lambda rom_id, only: 0)
    assert driver.run(rom, until="static") == 1
    from pipeline.autoboard.state import State
    notes = "\n".join(State.load(rom_id_for(identify(rom))).notes)
    assert "NOT FOUND: species" in notes and "engine_patch.json first" in notes


def test_firered_stops_engine_not_supported():
    rom = need(FIRERED)
    assert driver.run(rom) == 1
    d = paths.ROMS / rom_id_for(identify(rom))
    assert "not supported" in (d / "onboarding_report.md").read_text()
    assert not list(d.glob("extracted/*.json"))


def test_finished_phase_is_not_redone(monkeypatch):
    rom = need(EMERALD)
    calls = []
    monkeypatch.setattr(driver, "run_extract", lambda rom_id, only: calls.append(rom_id) or 0)
    assert driver.run(rom, until="static") == 0
    assert driver.run(rom, until="static") == 0
    assert len(calls) == 1


def test_real_run_active_refuses_before_anything():
    rom = need(EMERALD)
    run = paths.ROMS / "some-rom" / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"story": "tides", "status": "active"}))
    launch.SESSION.write_text(json.dumps({"rom_id": "some-rom", "run_id": "r1"}))
    assert driver.run(rom) == 2
    assert not (paths.ROMS / rom_id_for(identify(rom))).exists()


def test_no_layout_matches_stops_with_strides(monkeypatch):
    rom = need(EMERALD)
    monkeypatch.setattr(driver, "LAYOUT_FILES", {"expansion": "layout_expansion_1_9_3.json"})
    assert driver.run(rom) == 1
    report = (paths.ROMS / rom_id_for(identify(rom)) / "onboarding_report.md").read_text()
    assert "engine not supported: no layout matches" in report and "'species': None" in report


def _seed(rom: Path, **kw) -> str:
    from pipeline.rom.profile import Profile, save_profile

    info = identify(rom)
    rom_id = rom_id_for(info)
    (paths.ROMS / rom_id).mkdir(parents=True)
    save_profile(Profile(rom_id=rom_id, sha1=info.sha1, base="unknown", **kw))
    return rom_id


def test_skeleton_profile_takes_the_picked_layout(monkeypatch):
    rom = need(EMERALD)
    rom_id = _seed(rom, layout="expansion")
    monkeypatch.setattr(driver, "run_extract", lambda rom_id, only: 0)
    assert driver.run(rom, until="static") == 0
    assert load_profile(rom_id).layout == "vanilla"


def test_profile_with_data_and_other_layout_stops(monkeypatch):
    rom = need(EMERALD)
    rom_id = _seed(rom, layout="expansion", rom_tables={"species": {"addr": "0x08000000"}})
    from pipeline.autoboard.state import State
    State(rom_id).save()            # a resume: without onboarding state, --auto refuses a ROM dir with data
    assert driver.run(rom) == 1
    assert "profile layout expansion differs from the picked vanilla" in \
        (paths.ROMS / rom_id / "onboarding_report.md").read_text()
    assert load_profile(rom_id).rom_tables == {"species": {"addr": "0x08000000"}}
    assert not (paths.ROMS / rom_id / "rom").exists()


def test_extract_exception_stops_with_traceback_and_saves_state(monkeypatch):
    rom = need(EMERALD)

    def boom(rom_id, only):
        print("halfway")
        raise RuntimeError("extract broke")
    monkeypatch.setattr(driver, "run_extract", boom)
    assert driver.run(rom) == 1
    from pipeline.autoboard.state import State
    notes = "\n".join(State.load(rom_id_for(identify(rom))).notes)
    assert "nuz extract exited 1" in notes and "halfway" in notes and "RuntimeError: extract broke" in notes


def test_tracked_vanilla_dir_with_data_is_refused():
    rom = need(EMERALD)
    rom_id = _seed(rom, layout="vanilla", rom_tables={"species": {"addr": "0x08000000"}})
    assert driver.run(rom) == 2
    assert load_profile(rom_id).rom_tables == {"species": {"addr": "0x08000000"}}
    assert not (paths.ROMS / rom_id / "onboarding").exists()


def test_layout_with_auto_is_refused(capsys):
    from pipeline import cli

    assert cli.main(["onboard", "rom.gba", "--auto", "--layout", "vanilla"]) == 2
    assert "--layout" in capsys.readouterr().err
