import json

import pytest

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
    assert pika["family"] == int(pichu_id)
    for n in ("pikachu", "raichu", "pichu"):
        for k, _ in _by_name(data, n):
            assert data[k]["family"] == int(pichu_id)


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
        if ok:
            S.step_species(ctx)
        else:       # the step fails (run_extract prints it to stderr and exits non-zero), the old json stays
            with pytest.raises(S.AnchorCheckFailed, match="species.json NOT written"):
                S.step_species(ctx)
        assert (written == ["species"]) is ok and ("species" in ctx.data) is ok
        assert ok or any("NOT written" in n for n in ctx.report.notes)


def test_failed_step_is_printed_to_stderr_and_exits_non_zero_while_other_steps_run(tmp_path, monkeypatch, capsys):
    import pipeline.rom.extract as ex
    import pipeline.rom.profile as pm
    from pipeline.rom.extract.output import Report
    from pipeline.rom.profile import Profile

    monkeypatch.setattr(pm, "rom_dir", lambda i: tmp_path)
    monkeypatch.setattr(ex, "rom_dir", lambda i: tmp_path)
    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / "x.gba").write_bytes(bytes(0x100))
    pm.save_profile(Profile("t", "sha", "pokeemerald", "expansion"))
    ran = []

    def bad(ctx):
        raise ex.AnchorCheckFailed("species.json NOT written: anchors wrong")
    monkeypatch.setattr(ex, "_finders", lambda: {})
    monkeypatch.setattr(ex, "STEPS", {"species": ex.Step(bad), "items": ex.Step(lambda ctx: ran.append("items"))})
    monkeypatch.setattr(Report, "write", lambda self, rom_id: tmp_path / "report.md")
    assert ex.run_extract("t", None) == 1
    assert ran == ["items"]
    assert "step species failed: species.json NOT written" in capsys.readouterr().err


def test_species_json_names_the_hidden_ability_apart(monkeypatch):
    """A trainer mon with no set ability takes slot 0 or 1, never the hidden slot (+0x1C): species.json must tell it
    apart. `abilities` stays the deduped list; `hidden_ability` is null when the hidden slot adds nothing new."""
    from types import SimpleNamespace as NS

    from pipeline.rom.extract import species as S
    from pipeline.rom.tables import Species

    names = {1: "Own Tempo", 2: "Tangled Feet", 3: "Contrary", 4: "Levitate"}
    mons = {1: Species(1, "Spinda", {k: 1 for k in ("hp", "atk", "def", "spa", "spd", "spe")}, (0,), (1, 2, 3), 45),
            2: Species(2, "Baltoy", {k: 1 for k in ("hp", "atk", "def", "spa", "spd", "spe")}, (0,), (4, 0, 4), 45),
            3: Species(3, "Plain", {k: 1 for k in ("hp", "atk", "def", "spa", "spd", "spe")}, (0,), (1, 0, 0), 45)}
    tables = NS(species=lambda i: mons.get(i, Species(i, "", {}, (), (), 0)), evolutions=lambda i: [],
                ability=lambda a: NS(name=names.get(a, "")))
    monkeypatch.setattr(S, "growth_rate", lambda ctx, i: "fast")
    monkeypatch.setattr(S, "exp_yield", lambda ctx, i: 1)
    out = S.decode_species(NS(tables=tables, profile=NS(rom_tables={"species": {"count": 4}})))
    assert out["1"]["abilities"] == ["Own Tempo", "Tangled Feet", "Contrary"] and out["1"]["hidden_ability"] == "Contrary"
    assert out["2"]["abilities"] == ["Levitate"] and out["2"]["hidden_ability"] is None
    assert out["3"]["hidden_ability"] is None


def test_a_missing_tile_table_is_a_failed_check_and_the_steps_still_run(tmp_path, monkeypatch):
    """Final review (world 6): the tile table's readers fall back to the hand list, so it does not abort the extraction."""
    import pipeline.rom.extract as ex
    import pipeline.rom.profile as pm
    from pipeline.rom.extract.output import Report
    from pipeline.rom.profile import Profile

    monkeypatch.setattr(pm, "rom_dir", lambda i: tmp_path)
    monkeypatch.setattr(ex, "rom_dir", lambda i: tmp_path)
    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / "x.gba").write_bytes(bytes(0x100))
    pm.save_profile(Profile("t", "sha", "pokeemerald", "expansion"))
    ran, checks = [], []
    monkeypatch.setattr(ex, "_finders", lambda: {"tile_attributes": lambda rom: {"not_found": "2 candidates"}})
    monkeypatch.setattr(ex, "STEPS", {"items": ex.Step(lambda ctx: ran.append("items"))})
    monkeypatch.setattr(Report, "write", lambda self, rom_id: tmp_path / "report.md")
    monkeypatch.setattr(Report, "check", lambda self, name, ok, why="": checks.append((name, ok, why)))
    assert ex.run_extract("t", None) == 0 and ran == ["items"]
    assert checks == [("table tile_attributes found", False, "2 candidates; its readers use their fallback")]


@pytest.mark.parametrize("vanilla, kept", [(True, False), (False, True)])
def test_a_species_named_question_marks_is_dropped_only_on_the_vanilla_layout(monkeypatch, vanilla, kept):
    from types import SimpleNamespace as NS

    from pipeline.rom.extract import species as S
    from pipeline.rom.tables import Species

    stats = {k: 1 for k in ("hp", "atk", "def", "spa", "spd", "spe")}
    mons = {1: Species(1, "Plain", stats, (0,), (1, 0, 0), 45), 2: Species(2, "?", stats, (0,), (1, 0, 0), 45)}
    tables = NS(species=lambda i: mons.get(i, Species(i, "", {}, (), (), 0)), evolutions=lambda i: [],
                ability=lambda a: NS(name="A"), vanilla=vanilla)
    monkeypatch.setattr(S, "growth_rate", lambda ctx, i: "fast")
    monkeypatch.setattr(S, "exp_yield", lambda ctx, i: 1)
    out = S.decode_species(NS(tables=tables, profile=NS(rom_tables={"species": {"count": 3}})))
    assert ("2" in out) is kept and "1" in out
