"""Discovery steps that press keys or walk the player are refused while a real run is active (nothing pressed),
allowed on a test run, and allowed with no active run (first-time onboarding of a ROM has none)."""
import argparse
import json

import pytest

from pipeline import cli, dev
from pipeline.launch import launch
from pipeline.rom.discover import runner
from pipeline.rom.discover.core import ALL_STEPS, EXTRA_STEPS, PRESSING_STEPS

ROM = "rom1"
READ_ONLY = sorted(set(ALL_STEPS + EXTRA_STEPS) - PRESSING_STEPS - {"battle_text_wait", "egg_hatch"})


class Passed(Exception):
    """discover() got past the gate (to identifying the ROM)."""


class KeyClient:
    def __init__(self):
        self.keys = []

    def press(self, presses):
        self.keys.append(presses)

    def __getattr__(self, name):           # any other bridge call: discovery went on, which these tests never want
        raise AssertionError(f"client.{name} called")


@pytest.fixture
def session(tmp_path, monkeypatch, real_active_run):
    from pipeline import paths
    monkeypatch.setattr(launch, "SESSION", tmp_path / "session.json")
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")

    def boom(_path):
        raise Passed
    monkeypatch.setattr(runner, "identify", boom)

    def make(story=None):
        if story is None:                    # `./start.sh <rom>` with no run id: onboarding
            launch.SESSION.write_text(json.dumps({"rom_id": ROM, "run_id": None}))
            return
        d = tmp_path / "roms" / ROM / "runs" / "r1"
        d.mkdir(parents=True, exist_ok=True)
        (d / "run.json").write_text(json.dumps({"story": story, "status": "active"}))
        launch.SESSION.write_text(json.dumps({"rom_id": ROM, "run_id": "r1"}))
    return make


def test_the_pressing_steps_are_named():
    assert PRESSING_STEPS == {"position", "dialogue", "field_menus", "battle_ram", "battle_bag", "battle_doubles",
                              "learn_move", "pc_storage", "naming_screen", "mart", "run_state", "hm_unlearned", "load_map"}


@pytest.mark.parametrize("step", sorted(PRESSING_STEPS) + [None])     # None: a full run (walks the player)
def test_a_pressing_step_is_refused_on_a_real_run_with_nothing_pressed(session, step):
    session("main-story")
    c = KeyClient()
    with pytest.raises(dev.DevError, match="real runs never"):
        runner.discover(ROM, client=c, rom_path=launch.SESSION, only=None if step is None else {step})
    assert c.keys == []


@pytest.mark.parametrize("story", ["pipeline-tests", None])
@pytest.mark.parametrize("step", sorted(PRESSING_STEPS) + [None])
def test_a_pressing_step_runs_on_a_test_run_or_with_no_run(session, step, story):
    session(story)
    with pytest.raises(Passed):
        runner.discover(ROM, client=KeyClient(), rom_path=launch.SESSION, only=None if step is None else {step})


@pytest.mark.parametrize("step", READ_ONLY)
def test_a_read_only_step_is_not_gated(session, step):
    session("main-story")
    with pytest.raises(Passed):
        runner.discover(ROM, client=KeyClient(), rom_path=launch.SESSION, only={step})


def test_the_cli_says_refused(session, capsys):
    session("main-story")
    ns = argparse.Namespace(rom_id=ROM, only="battle_doubles", layout=None)
    assert cli.cmd_discover(ns) == 1
    assert "refused: battle_doubles presses keys" in capsys.readouterr().err
