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
