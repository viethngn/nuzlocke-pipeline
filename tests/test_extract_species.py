import json

import pytest

from pipeline.nuzlocke.families import load_families
from pipeline.paths import rom_dir

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
EXTRACTED = rom_dir(SEAGLASS) / "extracted"


def _by_name(data, name):
    return [(k, v) for k, v in data.items() if v["name"].lower() == name]


@needs_rom
def test_species_json_bulbasaur_and_pikachu():
    data = json.loads((EXTRACTED / "species.json").read_text())
    _, bulb = _by_name(data, "bulbasaur")[0]
    assert bulb["catch_rate"] == 45 and bulb["types"] == ["Grass", "Poison"]
    assert bulb["evolutions"][0]["target_name"] == "Ivysaur"
    pid, pika = next((k, v) for k, v in _by_name(data, "pikachu") if v["evolutions"])
    pichu_id, pichu = _by_name(data, "pichu")[0]
    assert any(e["target"] == int(pid) for e in pichu["evolutions"])
    assert pika["family"] == int(pichu_id) == load_families(EXTRACTED)[int(pid)]
    fam = load_families(EXTRACTED)
    for n in ("pikachu", "raichu", "pichu"):
        for k, _ in _by_name(data, n):
            assert fam[int(k)] == int(pichu_id)


@needs_rom
def test_species_json_growth_rates_on_known_species():
    data = json.loads((EXTRACTED / "species.json").read_text())
    want = {"bulbasaur": "medium_slow", "magikarp": "slow", "pikachu": "medium_fast", "lotad": "medium_slow",
            "wurmple": "medium_fast", "ralts": "slow", "chansey": "fast"}
    for name, rate in want.items():
        assert _by_name(data, name)[0][1]["growth_rate"] == rate
    assert all(v["growth_rate"] in {"medium_fast", "erratic", "fluctuating", "medium_slow", "fast", "slow"}
               for v in data.values())


def test_failed_anchor_check_does_not_write_species_json(monkeypatch):
    """growth_rate and exp_yield are read at 1.9.3 offsets: when the anchor species read back wrong, species.json is not
    written (the old one stays) and the report says why."""
    from types import SimpleNamespace as NS

    from pipeline.rom.extract import output
    from pipeline.rom.extract import species as S
    from pipeline.rom.extract.output import Report

    good = {}
    for n in {**S.GROWTH_ANCHORS, **S.EXP_YIELD_ANCHORS}:
        good[n] = {"name": n, "growth_rate": S.GROWTH_ANCHORS.get(n, "fast"), "exp_yield": S.EXP_YIELD_ANCHORS.get(n, 1),
                   "family": 1}
    written = []
    monkeypatch.setattr(output, "write_json", lambda rom_id, name, data: written.append(name))
    for data, ok in ((good, True), ({**good, "Ralts": {**good["Ralts"], "growth_rate": "erratic"}}, False)):
        written.clear()
        monkeypatch.setattr(S, "decode_species", lambda ctx, d=data: d)
        ctx = NS(rom_id="t", data={}, report=Report())
        S.step_species(ctx)
        assert (written == ["species"]) is ok and ("species" in ctx.data) is ok
        assert ok or any("NOT written" in n for n in ctx.report.notes)
