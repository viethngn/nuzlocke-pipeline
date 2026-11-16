import json

import pytest

from pipeline.cli import main
from pipeline.paths import rom_dir
from pipeline.rom.profile import load_profile
from pipeline.rom.tables import tables_json
from pipeline.world.rom_image import RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


@pytest.fixture(scope="module")
def data():
    return tables_json(RomImage(ROM_FILE), load_profile(SEAGLASS))


@needs_rom
def test_tables_json_shape(data):
    assert data["counts"]["species"] == {"size": 1489, "named": 502}
    assert len(data["species"]) == 502
    assert set(data) == {"counts", "species", "moves", "items", "abilities", "type_chart"}
    assert set(data["species"][0]) == {"id", "name", "types", "base", "abilities"}
    pound = next(m for m in data["moves"] if m["name"] == "Pound")
    assert set(pound) == {"id", "name", "type", "category", "power", "accuracy", "pp",
                          "priority", "effect_name", "description"}
    assert pound["description"]
    assert any(i["tm_move"] for i in data["items"])
    assert data["type_chart"]["Normal"]["Ghost"] == 0
    json.dumps(data)


@needs_rom
def test_cli_json_readonly(capsys):
    prof = rom_dir(SEAGLASS) / "profile.json"
    before = (prof.read_bytes(), prof.stat().st_mtime_ns)
    assert main(["tables", SEAGLASS, "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["species"]) == 502
    assert (prof.read_bytes(), prof.stat().st_mtime_ns) == before
