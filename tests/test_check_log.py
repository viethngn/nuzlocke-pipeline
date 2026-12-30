import json

from pipeline.cli import main
from pipeline.run.check_log import check_log

HIT = {"move": "Ember", "source": "move", "side": "you", "damage": 7, "text": "Hot used Ember!", "unknown": []}
FOE = {"personality": 9, "species": 69, "nickname": None}
MINE = {"personality": 255, "species": 255, "nickname": "Hot"}


def ev(i, type, data, **kw):
    return {"id": f"e{i:06d}", "type": type, "data": data, **kw}


def good():
    return [
        ev(1, "map_enter", {"first_visit": True, "to": [0, 17]}, shot="shots/e000001.png"),
        ev(2, "catch", {"species": 255, "personality": 255, "nickname": "Hot", "level": 5}),
        ev(3, "battle_start", {"kind": "wild"}, shot="shots/e000003.png"),
        ev(4, "turn", {"text": "Foe fainted!", "hits": [HIT]}),
        ev(5, "ko", {"hit": HIT, "attacker": MINE, "target": FOE, "turn": 1, "personality": 9,
                     "battle_kind": "wild", "unknown": []}, shot="shots/e000005.png"),
        ev(6, "faint", {"hit": HIT, "attacker": FOE, "target": MINE, "turn": 2, "personality": 255,
                        "battle_kind": "wild", "unknown": []}, shot="shots/e000006.png"),
        ev(7, "death", {"personality": 255, "cause": "x", "cause_event": "e000006"}, shot="shots/e000007.png"),
        ev(8, "battle_end", {"outcome": "won"}, shot="shots/e000008.png"),
    ]


def run(tmp_path, events, state="auto", shots=True):
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    if shots:
        (tmp_path / "shots").mkdir(exist_ok=True)
        for e in events:
            if e.get("shot"):
                (tmp_path / e["shot"]).write_bytes(b"png")
    if state == "auto":  # the party the good log leaves: the one mon died, so nobody is in the party
        state = {"party": [], "last_event_id": "e000008"}
    if state is not None:
        (tmp_path / "state.json").write_text(json.dumps(state))
    return check_log(tmp_path)


def kinds(g):
    return sorted(x["kind"] for x in g)


def test_clean_log(tmp_path):
    assert run(tmp_path, good()) == []


def test_battle_without_hits(tmp_path):
    log = good()
    log[3]["data"]["hits"] = []
    g = run(tmp_path, log)
    assert kinds(g) == ["battle_without_hits"] and g[0]["event"] == "e000003"


def test_moment_missing_field(tmp_path):
    log = good()
    log[4]["data"]["target"] = None
    log[5]["data"]["target"] = None
    log[5]["data"]["unknown"] = ["target"]     # named in unknown: present
    g = run(tmp_path, log)
    assert kinds(g) == ["moment_missing_field"] and g[0]["event"] == "e000005" and "target" in g[0]["detail"]


def test_faint_without_death(tmp_path):
    g = run(tmp_path, good()[:6] + good()[7:], state=None)
    assert kinds(g) == ["faint_without_death"] and g[0]["event"] == "e000006"


def test_missing_shot_file(tmp_path):
    log = good()
    log[4]["shot"] = None
    log[4]["shot_error"] = "OSError: boom"
    log[7]["shot"] = "shots/gone.png"
    run(tmp_path, log)
    (tmp_path / "shots" / "gone.png").unlink()
    g = check_log(tmp_path)
    assert kinds(g) == ["missing_shot_file"] * 2
    assert any("boom" in x["detail"] for x in g)
    assert {x["event"] for x in g} == {"e000005", "e000008"}


def test_map_without_first_shot(tmp_path):
    log = good()
    del log[0]["shot"]
    g = run(tmp_path, log)
    assert kinds(g) == ["map_without_first_shot"] and g[0]["event"] == "e000001"


def test_missing_personality(tmp_path):
    log = good()
    log[1]["data"]["personality"] = None
    log.insert(2, ev(20, "level_up", {"level": 6, "unknown": ["personality"]}))
    g = run(tmp_path, log)
    assert kinds(g) == ["missing_personality"] and g[0]["event"] == "e000002"


def test_cast_out_of_step(tmp_path):
    g = run(tmp_path, good(), state={"party": [{"species": 77, "nickname": "Stray", "hp": 10}], "last_event_id": "e000008"})
    assert kinds(g) == ["cast_out_of_step"]
    # Hot died: still carried in the party (with HP after a white-out's revive) it is the dead member, not a stranger
    assert run(tmp_path, good(), state={"party": [{"species": 255, "nickname": "Hot", "hp": 10}]}) == []


def test_cli_exit_codes(tmp_path, monkeypatch, capsys):
    run(tmp_path, good())
    monkeypatch.setattr("pipeline.cli._find_run", lambda r, rom=None: tmp_path)
    assert main(["check-log", "r"]) == 0
    capsys.readouterr()
    (tmp_path / "shots" / "e000008.png").unlink()
    assert main(["check-log", "r", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)[0]["kind"] == "missing_shot_file"


def test_cli_run_id_shared_by_two_roms(tmp_path, monkeypatch, capsys):
    import pytest

    from pipeline import paths

    monkeypatch.setattr(paths, "ROMS", tmp_path)
    for rom in ("alpha-rom", "beta-rom"):
        (tmp_path / rom / "runs" / "run-001").mkdir(parents=True)
        run(tmp_path / rom / "runs" / "run-001", good())
    (tmp_path / "alpha-rom" / "runs" / "run-001" / "shots" / "e000008.png").unlink()  # alpha has a gap, beta is clean
    with pytest.raises(SystemExit) as e:
        main(["check-log", "run-001"])
    assert "alpha-rom" in str(e.value) and "beta-rom" in str(e.value)
    assert main(["check-log", "beta-rom", "run-001"]) == 0
    assert main(["check-log", "alpha-rom", "run-001"]) == 1
    capsys.readouterr()
    with pytest.raises(SystemExit):
        main(["check-log", "gamma-rom", "run-001"])
    (tmp_path / "beta-rom" / "runs" / "run-001" / "events.jsonl").unlink()
    assert main(["check-log", "run-001"]) == 1      # one match left: alpha's, picked without a rom id


def test_trainer_required_for_trainer_battle(tmp_path):
    log = good()
    log[4]["data"]["battle_kind"] = "trainer"
    g = run(tmp_path, log)
    assert kinds(g) == ["moment_missing_field"] and "trainer" in g[0]["detail"]
    log[4]["data"]["unknown"] = ["trainer"]
    assert run(tmp_path, log) == []


def test_unreadable_state_and_bad_line(tmp_path):
    run(tmp_path, good())
    (tmp_path / "state.json").write_text("{not json")
    with (tmp_path / "events.jsonl").open("a") as f:
        f.write("{torn\n")
    assert kinds(check_log(tmp_path)) == ["unreadable_event_line", "unreadable_state"]


def test_moment_unattributed(tmp_path):
    for hit in ({**HIT, "move": None}, {**HIT, "source": None}, {**HIT, "source": "other", "unknown": ["cause"], "move": None}):
        log = good()
        log[4]["data"]["hit"], log[4]["data"]["attacker"] = hit, None
        log[4]["data"]["unknown"] = ["attacker"]
        g = run(tmp_path, log)
        assert "moment_unattributed" in kinds(g) and next(x for x in g if x["kind"] == "moment_unattributed")["event"] == "e000005", hit
    log = good()                                  # residual damage has no attacker by design: not a gap
    log[5]["data"]["hit"] = {**HIT, "source": "poison", "move": None}
    log[5]["data"]["attacker"] = None
    assert run(tmp_path, log) == []


def test_one_problem_is_not_reported_twice(tmp_path):
    log = good()
    log[4]["data"]["attacker"] = None            # not named in `unknown`: missing_field says it already
    assert kinds(run(tmp_path, log)) == ["moment_missing_field"]


def test_line_separator_chars_are_not_unreadable(tmp_path):
    """json.dumps(ensure_ascii=False) writes U+2028 / U+0085 raw; str.splitlines() would split the event in two."""
    from pipeline.run.events import EventLog
    run(tmp_path, good())
    EventLog(tmp_path / "events.jsonl").append("narration", {"text": "a b\x85c"})
    assert "unreadable_event_line" not in kinds(check_log(tmp_path))


def test_shedinja_copy_is_its_own_cast_member(tmp_path):
    """Ninjask lives in the party; its Shedinja copy (same personality) fainted and died. Keyed apart only with species data."""
    from pipeline.rom.evo_methods import EVO_LEVEL_SHEDINJA
    run_dir = tmp_path / "roms" / "r" / "runs" / "x"
    run_dir.mkdir(parents=True)
    tgt = {"personality": 7, "species": "Shedinja", "species_id": 21, "nickname": "Husk"}  # actor._hit_snap's shape
    log = [ev(1, "gift", {"species": 20, "personality": 7, "nickname": "Bug", "level": 5}),
           ev(2, "evolution", {"decision": "allow", "from": "Nincada", "to": "Ninjask", "to_species": 22,
                               "personality": 7}, shot="shots/e000002.png"),
           ev(3, "gift", {"species": 21, "personality": 7, "nickname": "Husk", "level": 20}),
           ev(30, "battle_start", {"kind": "wild"}, shot="shots/e000030.png"),
           ev(4, "faint", {"hit": HIT, "attacker": FOE, "target": tgt, "turn": 1, "personality": 7,
                           "battle_kind": "wild", "unknown": []}, shot="shots/e000004.png"),
           ev(5, "death", {"personality": 7, "species": 21, "cause": "x", "cause_event": "e000004"},
              shot="shots/e000005.png"),
           ev(6, "record_error", {"tool": "battle_turn", "key": "event", "event": {}, "why": "x"}, segment=None)]
    state = {"party": [{"species": 22, "nickname": "Bug"}], "last_event_id": "e000006"}
    assert kinds(run(run_dir, log, state=state)) == ["cast_out_of_step"]  # no species data: today's result
    ex = tmp_path / "roms" / "r" / "extracted"
    ex.mkdir()
    (ex / "species.json").write_text(json.dumps({"20": {"evolutions": [{"method": EVO_LEVEL_SHEDINJA, "target": 21}]}}))
    assert run(run_dir, log, state=state) == []


def test_hit_above_preview(tmp_path):
    log = good()
    d = log[5]["data"]
    d["hit"] = {**HIT, "side": "foe", "move": "Bubble Beam", "damage": 73, "crit": False}
    d["target"] = {**MINE, "max_hp": 98}
    d["prediction"] = {"move": "Bubble Beam", "minPct": 40, "maxPct": 50, "critMaxPct": 75}
    g = run(tmp_path, log)
    assert kinds(g) == ["hit_above_preview"] and g[0]["event"] == "e000006"
    assert "the foe's Bubble Beam" in g[0]["detail"] and "73" in g[0]["detail"] and "49" in g[0]["detail"]
    d["hit"]["crit"] = True                       # a crit is held to critMaxPct: 73 <= 73.5
    assert run(tmp_path, log) == []
    d["hit"]["crit"] = False
    d["prediction"]["could_be_up_to"] = 80        # an unmodelled ability's bound is the top shown
    assert run(tmp_path, log) == []
    d["prediction"] = {"move": "Bubble Beam", "minPct": 40, "maxPct": 75}
    assert run(tmp_path, log) == []
    d["prediction"] = None                        # old logs: nothing to compare
    assert run(tmp_path, log) == []


def test_hit_above_preview_names_our_move(tmp_path):
    log = good()
    d = log[4]["data"]
    d["hit"] = {**HIT, "damage": 30}
    d["target"] = {**FOE, "max_hp": 20}
    d["prediction"] = {"move": "Ember", "maxPct": 100}
    g = run(tmp_path, log)
    assert kinds(g) == ["hit_above_preview"] and g[0]["detail"].startswith("our Ember hit for 30 HP")


def test_our_doubled_or_growing_hit_the_preview_showed_is_not_a_miss(tmp_path):
    log = good()
    d = log[4]["data"]
    d["hit"] = {**HIT, "damage": 30}
    d["target"] = {**FOE, "max_hp": 20}
    for shown in ({"x2_if_you_move_first": {"minPct": 170, "maxPct": 200, "critMaxPct": 300}}, {"grows_to": 160},
                  {"fullPct": [130, 155]}):
        d["prediction"] = {"move": "Ember", "maxPct": 100, **shown}
        assert run(tmp_path, log) == [], shown
    d["hit"]["crit"] = True
    d["hit"]["damage"] = 50
    d["prediction"] = {"move": "Ember", "maxPct": 100, "critMaxPct": 150,
                       "x2_if_you_move_first": {"maxPct": 200, "critMaxPct": 300}}
    assert run(tmp_path, log) == []


def test_a_foe_chain_hit_above_its_row_is_reported_even_under_grows_to(tmp_path):
    """The foe's row shows its next step; grows_to (the chain's top) is no bound on the foe's hit."""
    log = good()
    d = log[5]["data"]
    d["hit"] = {**HIT, "side": "foe", "move": "Rollout", "damage": 60, "crit": False}
    d["target"] = {**MINE, "max_hp": 98}
    d["prediction"] = {"move": "Rollout", "minPct": 20, "maxPct": 25, "grows_to": 200}
    assert kinds(run(tmp_path, log)) == ["hit_above_preview"]


def test_missing_nickname_trainer_and_cause_are_the_three_new_gaps(tmp_path):
    log = [ev(1, "catch", {"species": 255, "personality": 255, "level": 5}),
           ev(2, "battle_start", {"kind": "trainer"}, shot="shots/e000002.png"),
           ev(3, "battle_end", {"outcome": "won"}, shot="shots/e000003.png"),
           ev(4, "death", {"personality": 255, "nickname": None, "species": 255, "cause": {}, "cause_event": None},
              shot="shots/e000004.png")]
    g = run(tmp_path, log, state={"party": [], "last_event_id": "e000004"})
    assert kinds(g) == ["death_without_cause", "missing_nickname", "missing_trainer"]
    assert {x["kind"]: x["event"] for x in g} == {"death_without_cause": "e000004", "missing_nickname": "e000001",
                                                  "missing_trainer": "e000002"}
    # a battle_info names the battle; a name is given; nicknames not required: no gap
    log[0]["data"]["nickname"] = "Hot"
    log[3]["data"]["cause_event"] = "e000001"
    log.insert(2, ev(9, "battle_info", {"battle_start": "e000002", "trainer": "Youngster Joey"}))
    assert run(tmp_path, log, state={"party": [], "last_event_id": "e000004"}) == []
    log[0]["data"]["nickname"] = None
    (tmp_path / "rules.yaml").write_text("nicknames:\n  required: false\n")
    assert run(tmp_path, log, state={"party": [], "last_event_id": "e000004"}) == []


def test_binding_damage_is_not_held_to_its_moves_preview_row(tmp_path):
    log = good()
    d = log[5]["data"]
    d["hit"] = {**HIT, "side": "foe", "move": "Sand Tomb", "damage": 12, "text": "Hot is hurt by Sand Tomb!"}
    d["target"] = {**MINE, "max_hp": 98}
    d["prediction"] = {"move": "Sand Tomb", "minPct": 5, "maxPct": 7.6}
    assert run(tmp_path, log) == []
    d["hit"]["text"] = "Foe Trapinch used Sand Tomb!"
    assert kinds(run(tmp_path, log)) == ["hit_above_preview"]


def test_the_live_burials_and_renames_keep_the_cast_in_step(tmp_path):
    """run-live-checks-3 (round 2 live fault 24): an unnamed Torchic whose first evolution the log missed, then
    Combusken -> Blaziken; an unnamed Poochyena that evolved, died and was buried; an unnamed copy that died and was
    buried. The game renames the unnamed: state.json shows Blaziken and Mightyena."""
    run_dir = tmp_path / "roms" / "r" / "runs" / "x"
    run_dir.mkdir(parents=True)
    (tmp_path / "roms" / "r" / "extracted").mkdir()
    (tmp_path / "roms" / "r" / "extracted" / "species.json").write_text(json.dumps(
        {"255": {"name": "Torchic"}, "256": {"name": "Combusken"}, "257": {"name": "Blaziken"},
         "261": {"name": "Poochyena"}, "262": {"name": "Mightyena"}}))
    (run_dir / "rules.yaml").write_text("nicknames:\n  required: false\n")
    gift = lambda i, p, sp, n, lv: ev(i, "gift", {"species": sp, "personality": p, "nickname": n, "level": lv})  # noqa: E731
    hit = {**HIT, "side": "foe", "move": "Scratch", "text": "Wild Sandshrew used Scratch!"}
    faint = lambda i, p, sp: ev(i, "faint", {"hit": hit, "attacker": FOE, "target": {"personality": p, "species_id": sp},  # noqa: E731
                                             "turn": 1, "personality": p, "battle_kind": "wild", "unknown": []},
                                shot=f"shots/e{i:06d}.png")
    death = lambda i, p, sp, f: ev(i, "death", {"personality": p, "species": sp, "cause": {}, "cause_event": f},  # noqa: E731
                                   shot=f"shots/e{i:06d}.png")
    log = [gift(32, 1100000033, 255, "Torchic", 60), gift(34, 1100000032, 261, "Poochyena", 22),
           gift(36, 1100000031, 261, "Poochyena", 22),
           faint(311, 1100000032, 261), death(312, 1100000032, 261, "e000311"),
           ev(507, "evolution", {"decision": "allow", "from": "Poochyena", "to": "Mightyena", "to_species": 262,
                                 "personality": 1100000031}, shot="shots/e000507.png"),
           ev(1016, "pc_deposit", {"personality": 1100000032, "species": 261, "why": "bury"}),
           ev(1017, "party_change", {"added": [], "removed": [{"personality": 1100000032, "species": 261}]}),
           ev(1747, "evolution", {"decision": "allow", "from": "Combusken", "to": "Blaziken", "to_species": 257,
                                  "personality": 1100000033}, shot="shots/e001747.png"),
           faint(2243, 1100000031, 262), death(2244, 1100000031, 262, "e002243")]
    state = {"party": [{"species": 257, "nickname": "Blaziken"}, {"species": 262, "nickname": "Mightyena", "hp": 0}],
             "last_event_id": "e002244"}
    g = run(run_dir, log, state=state)
    assert "cast_out_of_step" not in kinds(g), g


def test_a_lent_party_in_state_is_not_out_of_step(tmp_path):
    log = good()[:1] + [ev(9, "rule_note", {"note": "temporary_party", "added": [{"personality": 50, "species": 2}],
                                            "removed": []})]
    assert run(tmp_path, log, state={"party": [{"species": 2, "nickname": "LENT"}], "last_event_id": "e000009"}) == []


def test_a_moment_written_while_no_battle_is_open_is_a_gap(tmp_path):
    log = good()
    log = [log[0], log[1], log[2], log[3], log[7], log[4], log[5], log[6]]      # the battle_end before its ko and faint
    g = run(tmp_path, log)
    assert kinds(g) == ["moment_outside_battle", "moment_outside_battle"]
    assert [x["event"] for x in g] == ["e000005", "e000006"]


def test_an_encounter_judged_from_an_unconfirmed_surf_bit_is_flagged(tmp_path):
    log = good()
    enc = {"species": 69, "personality": 9, "area_key": "route-101", "method": "land", "verdict": "counts",
           "uses_area": True}
    log.insert(3, ev(20, "encounter", {**enc, "surf_bit_unconfirmed": True}))
    log.insert(4, ev(21, "encounter", enc))
    g = run(tmp_path, log)
    assert kinds(g) == ["surf_bit_unconfirmed"] and g[0]["event"] == "e000020"


def test_a_call_the_server_died_inside_is_a_gap_and_a_running_one_is_not(tmp_path):    # task 30 fault 2
    g = [ev(1, "goal_start", {"tool": "grind"}), *good()[2:5], ev(9, "goal_start", {"tool": "battle_turn"}),
         ev(10, "goal_end", {"tool": "battle_turn"}), ev(11, "goal_start", {"tool": "walk_to"})]
    gaps = [x for x in run(tmp_path, g, state=None) if x["kind"] == "call_without_end"]
    assert [x["event"] for x in gaps] == ["e000001"] and "grind" in gaps[0]["detail"]


def test_a_foes_pursuit_on_our_switch_is_held_to_its_doubled_number(tmp_path):
    log = good()
    d = log[5]["data"]
    d["target"] = {**MINE, "max_hp": 100}
    d["prediction"] = {"move": "Pursuit", "maxPct": 25, "critMaxPct": 38,
                       "if_you_switch": {"minPct": 40, "maxPct": 50, "critMaxPct": 75}}
    for damage, crit, want in ((50, False, []), (60, False, ["hit_above_preview"]), (75, True, []),
                               (80, True, ["hit_above_preview"])):
        d["hit"] = {**HIT, "side": "foe", "move": "Pursuit", "damage": damage, "crit": crit}
        assert kinds(run(tmp_path, log)) == want, (damage, crit)
