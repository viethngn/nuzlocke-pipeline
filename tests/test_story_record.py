import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parent.parent / ".claude/skills/story-beats/scripts/record.py"
_spec = importlib.util.spec_from_file_location("record", _SCRIPT)
record = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(record)

ROMS = Path(__file__).parent / "fixtures/story/roms"
TRY1 = ROMS / "fixture-rom-a/runs/try-1"
TRY2 = ROMS / "fixture-rom-a/runs/try-2"
SOLO = ROMS / "fixture-rom-b/runs/solo-1"


def test_qids_bare_for_one_run_qualified_for_two():
    one = record.load_runs([TRY1]); assert one[0]["qid"] == "e000000"
    two = record.load_runs([TRY1, TRY2]); assert two[-1]["qid"] == "try-2:e000011"


def test_bare_id_with_two_runs_is_refused():
    evs = record.load_runs([TRY1, TRY2])
    with pytest.raises(ValueError, match="try-1.*try-2"): record.resolve("e000003", evs)


def test_unknown_id_is_refused():
    with pytest.raises(ValueError, match="try-1"): record.resolve("e999999", record.load_runs([TRY1]))


def test_groups_skip_noise_and_repeat_visits():
    evs = record.select(record.load_runs([TRY1]))
    assert [e["id"] for e in evs] == ["e000000", "e000001", "e000002", "e000003", "e000006", "e000007"]


def test_unknown_type_and_missing_segment_do_not_crash():
    assert record.group_of({"type": "weather", "data": {}}) is None
    assert record.select(record.load_runs([TRY2]))  # no segment key anywhere


def test_line_names_species_and_falls_back_to_id():
    evs = record.load_runs([TRY2]); names = record.species_names(TRY2)
    assert "Pebblet" in record.line(evs[1], names) and "Flint" in record.line(evs[1], names)
    solo = record.load_runs([SOLO]); assert "#" in record.line(solo[0], record.species_names(SOLO))


def test_every_fixture_line_is_one_line():
    evs = record.load_runs([TRY1, TRY2]); names = record.species_names(TRY1)
    lines = [record.line(e, names) for e in evs]
    assert all("\n" not in l for l in lines)
    by = {e["qid"]: l for e, l in zip(evs, lines)}
    assert "Gustling" in by["try-1:e000006"] and "Rival Ash" in by["try-1:e000006"]
    assert "Vine Lash" in by["try-2:e000004"] and "Tackle" not in by["try-2:e000004"]
    assert "The road remembers you." in by["try-2:e000003"]


def test_from_until_and_about():
    evs = record.load_runs([TRY1, TRY2])
    got = record.select(evs, start="try-2:e000000", until="try-2:e000003")
    assert [e["qid"] for e in got][0] == "try-2:e000000" and got[-1]["qid"] == "try-2:e000003"
    flint = record.select(evs, about="flint")
    assert {e["run"] for e in flint} == {"try-1", "try-2"}   # nickname history counts


def test_about_matches_species_name_and_kinds_take_types():
    evs = record.load_runs([TRY2])
    assert [e["id"] for e in record.select(evs, about="sproutling")] == ["e000000", "e000005", "e000006"]
    assert [e["id"] for e in record.select(evs, kinds=["level_up", "scene"])] == ["e000002", "e000003", "e000007"]


def test_cli_prints_lines(capsys):
    assert record.main([str(TRY1), "--kinds", "outcome"]) == 0
    assert "death" in capsys.readouterr().out
