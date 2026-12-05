import importlib.util
import json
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
    # real battle lines name our mon by nickname, so a species search finds only outcome lines
    assert [e["id"] for e in record.select(evs, about="sproutling")] == ["e000000", "e000006"]
    assert [e["id"] for e in record.select(evs, about="moss")] == ["e000000", "e000004", "e000005", "e000006"]
    assert [e["id"] for e in record.select(evs, kinds=["level_up", "scene"])] == ["e000002", "e000003", "e000007"]


def test_line_names_the_place():
    evs = record.load_runs([TRY1, TRY2]); names = record.species_names(TRY2)
    death = record.line(evs[-1], names)
    assert death.startswith("try-2:e000011 · death @ Route 2 · ")
    assert " @ " not in record.line({"qid": "e1", "type": "badge", "data": {"badge": 1}}, names)


def test_turn_line_shows_our_mon_left_on_low_hp():
    evs = record.load_runs([TRY2]); names = record.species_names(TRY2)
    assert record.line(evs[4], names).endswith("used Vine Lash; Moss left at 3 HP")
    hits = [{"side": "you", "target": "Gustling", "damage": 5, "hp_after": 2},
            {"side": "foe", "target": "Moss", "damage": 9, "hp_after": 0},
            {"side": "foe", "move": "Growl", "target": "Moss", "damage": None, "hp_before": 19, "hp_after": 19}]
    assert "left at" not in record.line({"qid": "e1", "type": "turn", "data": {"hits": hits}}, names)


def test_cli_prints_lines(capsys):
    assert record.main([str(TRY1), "--kinds", "outcome"]) == 0
    assert "death" in capsys.readouterr().out


def test_state_tracks_rename_level_and_evolution_inference():
    evs = record.load_runs([TRY1, TRY2]); names = record.species_names(TRY2)
    s = record.state_at(evs, "try-2:e000007", names)   # after the evolution and level_up, before the snapshot
    moss = next(m for m in s["mons"] if m["key"] == 21)
    assert moss["species"] == "Sprouthorn" and "species" in moss["inferred"]
    assert moss["level"] == 7 and "level" in moss["inferred"]
    assert s["badges"] == 0 and s["deaths"] == 0


def test_a_later_snapshot_clears_the_inferred_flag():
    evs = record.load_runs([TRY1, TRY2]); names = record.species_names(TRY2)
    s = record.state_at(evs, "try-2:e000009", names)   # the party_change at e000008 records species and level
    moss = next(m for m in s["mons"] if m["key"] == 21)
    assert moss["species"] == "Sprouthorn" and moss["level"] == 7 and moss["inferred"] == []
    assert s["badges"] == 1 and s["deaths"] == 0


def test_state_is_per_run_and_stops_at_ref():
    evs = record.load_runs([TRY1, TRY2]); names = record.species_names(TRY1)
    s = record.state_at(evs, "try-1:e000002", names)
    assert [m["name"] for m in s["mons"]] == ["Flint"] and s["mons"][0]["names"] == ["Pebblet", "Flint"]
    assert s["mons"][0]["alive"]


def test_evolution_with_no_later_snapshot_is_unknown():
    evs = record.load_runs([TRY2])[:7]   # cut the log before the party_change
    s = record.state_at(evs, "e000006", record.species_names(TRY2))
    assert next(m for m in s["mons"] if m["key"] == 21)["species"] == "unknown"


def test_graveyard_across_tries_marks_reused_names():
    evs = record.load_runs([TRY1, TRY2]); g = record.graveyard(evs, record.species_names(TRY1))
    assert [d["qid"] for d in g] == ["try-1:e000006", "try-2:e000011"] and all(d["reused"] for d in g)
    assert "Gustling" in g[0]["cause"]


def test_death_line_falls_back_to_attacker_species_id():
    ev = {"qid": "e1", "type": "death", "data": {"nickname": "Flint", "cause": {"attacker": {"species_id": 4}}}}
    assert "Gustling" in record.line(ev, record.species_names(TRY1))


def test_cli_state_at_and_graveyard(capsys):
    assert record.main([str(TRY2), "--state-at", "e000009"]) == 0
    assert json.loads(capsys.readouterr().out)["badges"] == 1
    assert record.main([str(TRY1), str(TRY2), "--graveyard"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 2


def test_cli_missing_log_is_an_error(tmp_path, capsys):
    assert record.main([str(tmp_path)]) == 2
    assert capsys.readouterr().err.startswith("error:")


def test_cli_unknown_kind_is_an_error(capsys):
    assert record.main([str(TRY1), "--kinds", "outcomes"]) == 2
    assert "outcomes" in capsys.readouterr().err


def test_cli_bad_json_line_is_an_error(tmp_path, capsys):
    (tmp_path / "events.jsonl").write_text("{not json\n")
    assert record.main([str(tmp_path)]) == 2
    assert capsys.readouterr().err.startswith("error:")


def test_death_line_falls_back_to_cause_opponent():
    ev = {"qid": "e1", "type": "death", "data": {"nickname": "Flint", "cause": {"opponent": 4}}}
    assert "Gustling" in record.line(ev, record.species_names(TRY1))


def test_graveyard_species_default_names_are_not_reuse():
    def ev(run, i, t, **d):
        return {"run": run, "qid": f"{run}:e{i}", "id": f"e{i}", "type": t, "data": d}
    evs = [ev("a", 0, "gift", species=3, personality=1, nickname="Pebblet"),
           ev("b", 0, "gift", species=3, personality=2, nickname="Pebblet"),
           ev("b", 1, "death", species=3, personality=2, nickname="Pebblet", cause={"opponent": 4})]
    g = record.graveyard(evs, record.species_names(TRY1))
    assert g[0]["reused"] is False and g[0]["cause"] == "Gustling"


def test_seeded_error_depends_on_moss_being_sprouthorn_at_the_badge():
    evs = record.load_runs([TRY1, TRY2])
    s = record.state_at(evs, "try-2:e000009", record.species_names(TRY2))
    assert next(m for m in s["mons"] if m["name"] == "Moss")["species"] == "Sprouthorn"


def test_cli_notes_a_missing_species_file_once_on_stderr(capsys):
    assert record.main([str(SOLO), "--kinds", "outcome"]) == 0
    out, err = capsys.readouterr()
    assert out and "note:" not in out
    assert err.count("note:") == 1 and "species.json" in err
    assert record.main([str(TRY1), "--kinds", "outcome"]) == 0
    assert capsys.readouterr().err == ""


def _ev(i, t, **d):
    return {"run": "r", "qid": f"e{i}", "id": f"e{i}", "type": t, "data": d}


def test_two_evolutions_in_a_row_leave_the_first_unknown():
    evs = [_ev(0, "gift", species=1, personality=9, nickname="Quill"),
           _ev(1, "evolution", personality=9),
           _ev(2, "evolution", personality=9),
           _ev(3, "party_change", added=[{"personality": 9, "species": 2, "nickname": "Quill"}])]
    names = record.species_names(TRY1)
    first = record.state_at(evs, "e1", names)["mons"][0]
    assert first["species"] == "unknown" and "species" in first["inferred"]
    second = record.state_at(evs, "e2", names)["mons"][0]
    assert second["species"] == "Sprouthorn" and "species" in second["inferred"]


def test_a_species_less_evolution_after_a_snapshot_is_inferred_again():
    evs = [_ev(0, "gift", species=3, personality=9, nickname="Quill"),
           _ev(1, "evolution", personality=9),
           _ev(2, "party_change", added=[{"personality": 9, "species": 1, "nickname": "Quill"}]),
           _ev(3, "evolution", personality=9),
           _ev(4, "party_change", added=[{"personality": 9, "species": 2, "nickname": "Quill"}])]
    names = record.species_names(TRY1)
    assert record.state_at(evs, "e2", names)["mons"][0]["inferred"] == []
    again = record.state_at(evs, "e3", names)["mons"][0]
    assert again["species"] == "Sprouthorn" and again["inferred"] == ["species"]


def test_canceled_evolution_keeps_the_old_species():
    names = record.species_names(TRY1)
    base = [_ev(0, "gift", species=1, personality=9, nickname="Quill", level=5),
            _ev(1, "level_up", personality=9, level=6)]
    # recorded branch: a cancel still carries to_species, but the mon kept its form, level and name
    cancel = base + [_ev(2, "evolution", personality=9, decision="cancel", to_species=2, evolved=False)]
    m = record.state_at(cancel, "e2", names)["mons"][0]
    assert m["species"] == names.get(1, "#1") and m["level"] == 6 and m["name"] == "Quill" and m["inferred"] == []
    assert "stopped evolving into" in record.line(cancel[2], names)
    # inference branch: a later cancel is not "evolved again", so the earlier bare evolution still finds the snapshot
    infer = base + [_ev(2, "evolution", personality=9), _ev(3, "evolution", personality=9, decision="cancel", to_species=3),
                    _ev(4, "party_change", added=[{"personality": 9, "species": 2, "nickname": "Quill"}])]
    assert record.state_at(infer, "e3", names)["mons"][0]["species"] == names.get(2, "#2")
    # an accepted evolution still changes it
    allow = base + [_ev(2, "evolution", personality=9, decision="allow", to_species=2)]
    m = record.state_at(allow, "e2", names)["mons"][0]
    assert m["species"] == names.get(2, "#2") and m["level"] == 6 and m["name"] == "Quill"
