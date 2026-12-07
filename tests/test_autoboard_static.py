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
