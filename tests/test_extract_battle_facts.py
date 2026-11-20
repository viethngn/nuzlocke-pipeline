from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract.battle_facts import (ANCHORS, MOVE_FIELD_ANCHORS, find_move_fields, find_move_target_bits,
                                               step_battle_facts)
from pipeline.rom.extract.output import AnchorCheckFailed, Report

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
FIELDS = ("power", "type", "category", "pp", "priority")


class FakeTables:
    def __init__(self, targets: dict[str, int], fields: dict | None = None):
        fields = fields or {}
        names = list(dict.fromkeys([*targets, *fields]))
        self._ids = {n.lower(): i for i, n in enumerate(names, 1)}
        self._m = {i: SimpleNamespace(target=targets.get(n), **dict(zip(FIELDS, fields.get(n, (None,) * 5))))
                   for n, i in zip(names, self._ids.values())}

    def move_id(self, name):
        return self._ids.get(name.lower())

    def move(self, i):
        return self._m[i]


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


def test_move_fields_seaglass_values_verified():
    assert find_move_fields(FakeTables({}, dict(MOVE_FIELD_ANCHORS)))["kind"] == "verified"


def test_move_fields_two_rebalanced_still_verified():
    out = find_move_fields(FakeTables({}, MOVE_FIELD_ANCHORS | {"Pound": (50, 1, 0, 35, 0),
                                                                 "Surf": (95, 12, 1, 15, 0)}))
    assert out["kind"] == "verified"
    assert any(e.startswith("Pound") for e in out["evidence"])


def _ctx(tables, monkeypatch):
    import pipeline.rom.profile as prof
    monkeypatch.setattr(prof, "save_profile", lambda p: None)
    return SimpleNamespace(tables=tables, profile=SimpleNamespace(mechanics={}), report=Report())


def test_garbage_move_offsets_fail_the_step(monkeypatch):
    garbage = {n: (v[0] * 3 % 512, (v[1] + 4) % 21, 3, 0, 7) for n, v in MOVE_FIELD_ANCHORS.items()}
    ctx = _ctx(FakeTables(dict(ANCHORS), garbage), monkeypatch)
    with pytest.raises(AnchorCheckFailed):
        step_battle_facts(ctx)
    assert ctx.profile.mechanics["move_fields"]["kind"] == "unknown"


def test_move_target_mismatch_fails_the_step(monkeypatch):
    ctx = _ctx(FakeTables(ANCHORS | {"Earthquake": 8}, dict(MOVE_FIELD_ANCHORS)), monkeypatch)
    with pytest.raises(AnchorCheckFailed):
        step_battle_facts(ctx)
    assert ctx.profile.mechanics["move_fields"]["kind"] == "verified"


def test_step_passes_on_seaglass_values(monkeypatch):
    ctx = _ctx(FakeTables(dict(ANCHORS), dict(MOVE_FIELD_ANCHORS)), monkeypatch)
    step_battle_facts(ctx)
    assert ctx.profile.mechanics["move_fields"]["kind"] == "verified"
    assert all(ok for _, ok, _ in ctx.report.checks)


@pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
def test_seaglass_move_fields_rom():
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage

    out = find_move_fields(RomTables(RomImage(ROM_FILE), load_profile(SEAGLASS)))
    assert out["kind"] == "verified" and len(out["checked"]) == len(MOVE_FIELD_ANCHORS), out["evidence"]
