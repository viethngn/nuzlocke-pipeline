import json
import sys
from pathlib import Path

import pytest

from pipeline import paths
from pipeline.autoboard import agent, story_order
from pipeline.autoboard.driver import Ctx
from pipeline.autoboard.state import State
from pipeline.rom.profile import Profile, load_profile, save_profile

ROM_ID = "x-1"
AREAS = [{"id": "littleroot-town", "name": "LITTLEROOT TOWN", "maps": ["0.9"]},
         {"id": "route-101", "name": "ROUTE 101", "maps": ["0.16"]},
         {"id": "oldale-town", "name": "OLDALE TOWN", "maps": ["0.10"]}]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(agent, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(agent, "CONFIG", tmp_path / "agent.json")
    monkeypatch.delenv("NUZ_AGENT", raising=False)
    ex = tmp_path / "roms" / ROM_ID / "extracted"
    ex.mkdir(parents=True)
    (ex / "areas.json").write_text(json.dumps({"order_confirmed": False, "areas": AREAS}))
    save_profile(Profile(ROM_ID, "0" * 40, "E", "vanilla",
                         area_order={"order": [a["id"] for a in AREAS], "confirmed": False}))
    extracts = []
    monkeypatch.setattr(story_order, "run_extract", lambda rom_id, only: extracts.append((rom_id, only)) or 0)
    return extracts


def fake_agent(tmp_path, answers):
    """An agent command that echoes its prompt and answers ``answers[n]`` on its n-th call."""
    script = tmp_path / "fake_agent.py"
    script.write_text(
        "import sys, pathlib\n"
        f"c = pathlib.Path({str(tmp_path / 'count')!r})\n"
        "n = int(c.read_text()) if c.exists() else 0\n"
        "c.write_text(str(n + 1))\n"
        "print(sys.stdin.read())\n"
        "print('Route 101 comes right after Littleroot (walkthrough.md line 3).')\n"
        f"print('ANSWER: ' + {answers!r}[n])\n"
    )
    return f"{sys.executable} {script}"


def ctx(setting):
    st = State(ROM_ID)
    st.agent = setting
    return Ctx(Path("rom.gba"), ROM_ID, st)


def test_valid_order_is_written_confirmed_and_extract_reruns(tmp_path, isolated):
    docs = tmp_path / "roms" / ROM_ID / "docs"
    docs.mkdir()
    (docs / "walkthrough.md").write_text("Littleroot, then Route 101, then Oldale\n")
    order = ["littleroot-town", "route-101", "oldale-town"]
    c = ctx(fake_agent(tmp_path, [json.dumps(order)]))
    assert story_order.phase_story_order(c) is True
    ao = load_profile(ROM_ID).area_order
    assert ao["order"] == order and ao["confirmed"] is True and ao["by"] == "agent"
    assert not Path(ao["evidence"]).is_absolute()           # the profile is committed: no home path
    sent = (tmp_path / "roms" / ROM_ID / "onboarding" / "calls" / Path(ao["evidence"]).name).read_text()
    assert "walkthrough.md" in sent and "ROUTE 101" in sent and "0.16" in sent and "line 3" in sent
    assert isolated == [(ROM_ID, None)]


def test_unknown_area_name_retries_then_skips_without_writing(tmp_path, isolated):
    c = ctx(fake_agent(tmp_path, ['["littleroot-town", "petalburg-city"]', '["route-101", "route-101"]']))
    assert story_order.phase_story_order(c) is True          # a skip, not a stop: map order still plays
    calls = sorted((tmp_path / "roms" / ROM_ID / "onboarding" / "calls").glob("*-story_order.txt"))
    assert len(calls) == 2 and "petalburg-city" in calls[1].read_text()    # the retry names the bad entry
    assert load_profile(ROM_ID).area_order["confirmed"] is False
    assert isolated == []
    assert any("story_order: skipped" in n and "route-101" in n for n in c.state.notes)
    assert any("no docs" in n for n in c.state.notes)


def test_order_missing_areas_appends_them_in_map_order(tmp_path, isolated):
    c = ctx(fake_agent(tmp_path, ['["oldale-town"]']))
    assert story_order.phase_story_order(c) is True
    assert load_profile(ROM_ID).area_order["order"] == ["oldale-town", "littleroot-town", "route-101"]
    assert any("appended in map order: littleroot-town, route-101" in n for n in c.state.notes)


def test_extract_failure_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(story_order, "run_extract", lambda rom_id, only: print("boom") or 1)
    c = ctx(fake_agent(tmp_path, ['["route-101"]']))
    assert story_order.phase_story_order(c) is False
    assert any("nuz extract exited 1" in n and "boom" in n for n in c.state.notes)


def test_hand_confirmed_order_is_kept(tmp_path, isolated):
    order = ["route-101", "littleroot-town", "oldale-town"]
    save_profile(Profile(ROM_ID, "0" * 40, "E", "vanilla", area_order={"order": order, "confirmed": True}))
    c = ctx(fake_agent(tmp_path, ['["oldale-town"]']))
    assert story_order.phase_story_order(c) is True
    assert load_profile(ROM_ID).area_order["order"] == order
    assert not (tmp_path / "count").exists() and isolated == []
    assert any("kept" in n for n in c.state.notes)
