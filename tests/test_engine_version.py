import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.engine import ENGINE, EngineError, engine_data, engine_mismatch, load_engine_data, merge
from pipeline.rom.identify import identify, rhh_engine
from pipeline.rom.layout import LayoutError, LayoutSpec, load_layout

HNS = "pokemon-hns-79ee6df0"
HNS_ROM = Path.home() / "Documents/Games/GBA/Pokémon Heart and Soul (v2.0.6).gba"
E1152 = "pokeemerald-expansion 1.15.2"


def _p(engine, layout="expansion", rom_id=None):
    return SimpleNamespace(layout=layout, mechanics={"engine": engine} if engine else {}, rom_id=rom_id)


def _header(major, minor, patch, at=0x204):
    data = bytearray(0x400)
    data[at:at + 10] = b"RHHEXP" + bytes([major, minor, patch, 0])
    return bytes(data)


def test_rhh_header_synthetic(tmp_path):
    assert rhh_engine(_header(1, 15, 2)) == E1152
    assert rhh_engine(_header(1, 9, 3, at=0x208)) == ENGINE    # found by its magic, not a fixed offset
    assert rhh_engine(bytes(0x400)) is None                      # vanilla has no RHH header
    p = tmp_path / "x.gba"
    p.write_bytes(_header(1, 12, 0))
    assert identify(p).engine == "pokeemerald-expansion 1.12.0"


@pytest.mark.parametrize("path, want", [
    (HNS_ROM, E1152),
    # the header reads 1.9.2 untagged (a dev build after 1.9.1); the profile keeps 1.9.3, measured on anchors (D-055)
    (rom_dir("seaglass-3.0-b9f4d332") / "rom/Pokemon Seaglass V3.0.gba", "pokeemerald-expansion 1.9.2"),
    (rom_dir("emerald-us-f3ae0881") / "rom/1986 - Pokemon Emerald (U)(TrashMan).gba", None),
])
def test_rhh_header_real_roms(path, want):
    if not path.exists():
        pytest.skip(f"no ROM at {path}")
    assert identify(path).engine == want


def test_merge_recurses_into_dicts_and_replaces_the_rest():
    base = {"a": {"x": 1, "y": {"p": 1, "q": 2}}, "l": [1, 2], "k": 1}
    assert merge(base, {"a": {"y": {"q": 3, "r": 4}}, "l": [9], "n": 5}) == \
        {"a": {"x": 1, "y": {"p": 1, "q": 3, "r": 4}}, "l": [9], "k": 1, "n": 5}
    assert base["a"]["y"] == {"p": 1, "q": 2}    # the base is not mutated


def test_old_signature_unchanged_and_seaglass_keeps_1_9_3():
    assert engine_data("script_cmds").name == "expansion_1_9_3_script_cmds.json"
    assert engine_data("script_cmds", "expansion").name == "expansion_1_9_3_script_cmds.json"
    assert engine_data("script_cmds", "vanilla").name == "pokeemerald_script_cmds.json"
    sg = _p(ENGINE, rom_id="seaglass-3.0-b9f4d332")
    assert engine_data("script_cmds", sg) == engine_data("script_cmds")
    assert load_engine_data("script_cmds", sg) == load_engine_data("script_cmds")
    assert load_layout(sg).structs == json.loads(engine_data("script_cmds").parent.joinpath(
        "layout_expansion_1_9_3.json").read_text())["structs"]


def test_profile_engine_picks_files_and_merges_the_rom_patch():
    hns = _p(E1152, rom_id=HNS)
    assert engine_data("script_cmds", hns).name == "expansion_1_15_2_script_cmds.json"
    base = load_engine_data("script_cmds", _p(E1152))           # no rom id: no patch
    cmds = load_engine_data("script_cmds", hns)["cmds"]
    assert "0xe7" not in base["cmds"] and cmds["0xe7"]["name"] == "applymovement2"
    assert set(base["cmds"]) < set(cmds)
    ids = load_engine_data("battle_string_ids", hns)
    assert ids["ids"]["STRINGID_WILDPKMNDROPPEDITEM"] == 696 and ids["placeholders"]["B_RIVAL_NAME"] == 72
    L = load_layout(hns)
    assert L.name == E1152 and L.structs["species"]["size"] == 268
    assert L.structs["item"]["pockets"]["POCKET_MEDICINE"] == 1 and "POCKET_ITEMS" in L.structs["item"]["pockets"]
    assert L.mechanics["badge01_flag"] == 0x880 and L.mechanics["num_badges"] == 16
    assert load_layout(_p(E1152)).structs["species"]["size"] == 260


def test_engine_without_files_is_refused_never_the_nearest():
    msg = "no engine data for pokeemerald-expansion 1.12.0"
    assert engine_mismatch(_p("pokeemerald-expansion 1.12.0")).startswith(msg)
    with pytest.raises(EngineError, match=msg):
        engine_data("script_cmds", _p("pokeemerald-expansion 1.12.0"))
    with pytest.raises(LayoutError, match=msg):
        load_layout(_p("pokeemerald-expansion 1.12.0"))
    assert engine_mismatch(_p(E1152)) is None and engine_mismatch(_p(ENGINE)) is None


def test_layoutspec_two_arg_construction_still_works():
    assert LayoutSpec("x", {}).mechanics == {}


def test_tables_records_the_header_engine_and_reports_a_different_record(tmp_path, capsys):
    from pipeline.cli import _record_engine

    rom, plain = tmp_path / "h.gba", tmp_path / "v.gba"
    rom.write_bytes(_header(1, 15, 2))
    plain.write_bytes(bytes(0x400))
    new, same, other = SimpleNamespace(mechanics={}), _p(E1152), _p(ENGINE)
    for prof in (new, same, other):
        _record_engine(prof, rom)
    assert new.mechanics["engine"] == E1152 and same.mechanics["engine"] == E1152
    assert other.mechanics["engine"] == ENGINE and f"header reads {E1152}" in capsys.readouterr().err
    vanilla = SimpleNamespace(mechanics={})
    _record_engine(vanilla, plain)
    assert vanilla.mechanics == {}


def test_layout_files_stays_a_registry_and_engine_of_names_known_versions():
    from pipeline.rom.engine import DATA_DIR
    from pipeline.rom.layout import EXPANSION_LAYOUTS, LAYOUT_FILES, engine_of

    assert LAYOUT_FILES == {"expansion": "layout_expansion_1_9_3.json", "vanilla": "layout_pokeemerald.json"}
    assert all((DATA_DIR / f).exists() for f in [*LAYOUT_FILES.values(), *EXPANSION_LAYOUTS.values()])
    assert engine_of(_header(1, 15, 2)) == ("expansion", E1152)
    assert engine_of(_header(1, 9, 3)) == ("expansion", ENGINE)
    assert engine_of(_header(1, 9, 2)) is None and engine_of(bytes(0x400)) is None
    if HNS_ROM.exists():
        assert engine_of(HNS_ROM.read_bytes()) == ("expansion", E1152)


def test_rhh_engine_on_a_truncated_slice():
    assert rhh_engine(b"RHHEXP\x01\x0f") is None


def test_missing_data_file_is_an_engine_error():
    with pytest.raises(EngineError, match=f"no nosuch data for {E1152}"):
        engine_data("nosuch", _p(E1152))
    with pytest.raises(EngineError, match="no nosuch data for pokeemerald"):
        engine_data("nosuch", "vanilla")


def test_patch_for_another_base_is_refused(tmp_path, monkeypatch):
    import pipeline.rom.engine as eng

    assert json.loads((rom_dir(HNS) / "engine_patch.json").read_text())["engine"] == E1152
    (tmp_path / "engine_patch.json").write_text(json.dumps({"engine": E1152, "data": {}}))
    monkeypatch.setattr(eng, "rom_dir", lambda i: tmp_path)
    with pytest.raises(EngineError, match=f"{E1152}.*{ENGINE}|{ENGINE}.*{E1152}"):
        load_engine_data("script_cmds", _p(ENGINE, rom_id="x"))
    assert load_engine_data("script_cmds", _p(E1152, rom_id="x"))["cmds"]


def test_a_patch_for_another_engine_is_a_layout_error(monkeypatch):
    import pipeline.rom.layout as lay
    from pipeline.rom.engine import has_engine_files

    def bad(_p):
        raise EngineError("patches 1.9.3")
    monkeypatch.setattr(lay, "engine_patch", bad)
    with pytest.raises(lay.LayoutError, match="patches 1.9.3"):
        lay.load_layout(_p(E1152))
    assert has_engine_files(E1152) and not has_engine_files("pokeemerald-expansion 1.12.0") \
        and not has_engine_files("pokeemerald") and not has_engine_files(None)
