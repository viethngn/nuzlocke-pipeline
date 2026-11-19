from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract.battle_facts import ANCHORS, find_move_target_bits

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"


class FakeTables:
    def __init__(self, targets: dict[str, int]):
        self._ids = {n.lower(): i for i, n in enumerate(targets, 1)}
        self._t = {i: targets[n] for n, i in zip(targets, self._ids.values())}

    def move_id(self, name):
        return self._ids.get(name.lower())

    def move(self, i):
        return SimpleNamespace(target=self._t[i])


def test_anchors_match():
    out = find_move_target_bits(FakeTables(dict(ANCHORS)))
    assert out["kind"] == "expansion"
    assert out["checked"]["Haze"] == 272


def test_mismatch_unknown():
    out = find_move_target_bits(FakeTables(ANCHORS | {"Earthquake": 8}))
    assert out["kind"] == "unknown"
    assert any("Earthquake" in e for e in out["evidence"] if e.startswith("mismatch"))


def test_too_few_anchors_unknown():
    out = find_move_target_bits(FakeTables({n: ANCHORS[n] for n in list(ANCHORS)[:5]}))
    assert out["kind"] == "unknown"


@pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
def test_seaglass_move_targets_rom():
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage

    out = find_move_target_bits(RomTables(RomImage(ROM_FILE), load_profile(SEAGLASS)))
    assert out["kind"] == "expansion", out["evidence"]
