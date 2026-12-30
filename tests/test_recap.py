"""recap: the run so far read back from events.jsonl, the ledger and state.json (synthetic logs only)."""
import json

import pytest

from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.lookups import Extracted
from pipeline.run.events import EventLog
from pipeline.run.recap import recap


@pytest.fixture
def ex(tmp_path):
    d = tmp_path / "extracted"
    d.mkdir()
    areas = [{"id": f"route-{i}", "name": f"Route {i}", "maps": [f"0.{i}"]} for i in range(100, 150)]
    (d / "areas.json").write_text(json.dumps({"areas": areas}))
    (d / "species.json").write_text(json.dumps({"1": {"name": "Wingull", "family": 1},
                                                "2": {"name": "Heracross", "family": 2}}))
    (d / "bosses.json").write_text(json.dumps({
        "segments": [{"id": "badge-1", "kind": "badge", "cap": 15, "boss": "roxanne-1"},
                     {"id": "badge-2", "kind": "badge", "cap": 20, "boss": "brawly-2"}],
        "bosses": [{"id": "roxanne-1", "name": "Roxanne", "trainer": 1},
                   {"id": "brawly-2", "name": "Brawly", "trainer": 2}]}))
    return Extracted(d)


def write(run_dir, events, state=True, party=None, state_as_of="e000001"):
    log = EventLog(run_dir / "events.jsonl").open()
    for t, data, kw in events:
        log.append(t, data, **kw)
    if state:
        (run_dir / "state.json").write_text(json.dumps({
            "last_event_id": state_as_of, "mode": "overworld", "map": [0, 104], "area": "route-104", "area_name": "Route 104", "pos": [3, 4],
            "party": party or [{"species": 1, "species_name": "Wingull", "nickname": "Gale", "level": 12, "hp": 30,
                                "max_hp": 34}],
            "pc": {"current_box": 0, "counts": {"BOX1": 2, "BOX2": 0, "BOX14": 1},
                   "graveyard": {"box": 14, "name": "BOX14", "count": 1}}}))
    return RunLedger.from_events(EventLog(run_dir / "events.jsonl").since(None))


def note(topic, text):
    return ("narration", {"text": text, "kind": "note", "topic": topic}, {"source": "claude"})


def story(text):
    return ("narration", {"text": text}, {"source": "claude"})


def death(name, cause, map_name="Dewford Town: Gym"):
    return ("death", {"personality": hash(name) & 0xFFFF, "species": 1, "nickname": name, "level": 17,
                      "cause": cause}, {"source": "rules", "map": [3, 3], "map_name": map_name})


HERA = {"battle": "trainer", "trainer": None, "attacker": {"species": "Heracross", "name": "Foe Heracross"},
        "move": "Knock Off"}


def test_newest_note_per_topic_answered_questions_and_the_death_line(tmp_path, ex):
    run = tmp_path / "run"
    led = write(run, [
        note("winona-plan", "lead with Gale"),
        ("user_help", {"qid": "q001", "question": "which ladder?", "kind": "puzzle"}, {"source": "claude"}),
        ("user_help", {"qid": "q002", "question": "is a gift a catch?", "kind": "rules"}, {"source": "claude"}),
        ("user_answer", {"qid": "q001", "answer": "the left one"}, {"source": "user"}),
        note("shops", "Lilycove sells Ultra Balls"),
        note("winona-plan", "lead with Gale, then Bollard"),
        death("Harpoon", HERA),
        ("encounter", {"area_key": "route-101", "uses_area": True, "family": 1}, {"source": "rules"}),
        ("encounter", {"area_key": "route-102:old_rod", "uses_area": True, "family": 2}, {"source": "rules"}),
        ("encounter", {"area_key": "map:9.9", "uses_area": True, "family": 2}, {"source": "rules"}),
        ("catch", {"species": 1, "family": 1, "personality": 7, "nickname": "Gale"}, {"source": "rules"}),
        ("badge", {"badge": 1}, {"source": "tracker"}),
        ("battle_start", {"kind": "trainer", "trainer": "LEADER BRAWLY"}, {}),
        ("battle_end", {"outcome": "won"}, {}),
        ("battle_start", {"kind": "trainer"}, {}),
        ("battle_end", {"outcome": "won"}, {}),
    ])
    out = recap(run, ex, led)
    assert out["notes"] == [{"topic": "winona-plan", "text": "lead with Gale, then Bollard"},
                            {"topic": "shops", "text": "Lilycove sells Ultra Balls"}]
    assert out["open_questions"] == [{"qid": "q002", "kind": "rules", "question": "is a gift a catch?"}]
    assert out["dead"] == ["Harpoon (Wingull Lv 17): Heracross's Knock Off, trainer at Dewford Town: Gym"]
    assert out["as_of"] == "e000016" and out["badges"] == 1 and out["level_cap"] == 20
    assert out["next_boss"] == {"id": "brawly-2", "name": "Brawly"}
    assert out["areas_used"] == ["Route 101", "Route 102 (old_rod)", "map:9.9"] and out["families_caught"] == 1
    assert out["trainers_beaten"] == {"count": 2, "names": ["LEADER BRAWLY"], "names_unknown": 1}
    assert out["where"] == {"area": "Route 104", "map": [0, 104], "pos": [3, 4], "mode": "overworld"}
    assert out["party"] == [{"slot": 0, "name": "Gale", "species": "Wingull", "level": 12, "hp": "30/34"}]
    assert out["pc"] == {"boxes": {"BOX1": 2, "BOX14": 1}, "graveyard": 1}


def test_a_death_without_its_cause_says_unknown_and_a_wild_one_says_wild(tmp_path, ex):
    run = tmp_path / "run"
    led = write(run, [death("Kelp", {"battle": "wild", "trainer": None, "unknown": ["opponent", "move"]}, "Route 119"),
                      death("Buoy", {"battle": "trainer", "trainer": "LEADER WINONA", "attacker": {"species": "Altaria"},
                                     "move": "Aerial Ace"})])
    assert recap(run, ex, led)["dead"] == ["Kelp (Wingull Lv 17): cause unknown, wild at Route 119",
                                           "Buoy (Wingull Lv 17): Altaria's Aerial Ace, LEADER WINONA at Dewford Town: Gym"]


@pytest.mark.parametrize("cause, how", [
    ({"battle": "wild", "trainer": None, "self": True, "self_kind": "confusion", "unknown": []},
     "hurt itself in its confusion"),
    ({"battle": "wild", "trainer": None, "self": True, "move": "Explosion", "unknown": []}, "its own Explosion"),
    ({"battle": "wild", "trainer": None, "self": True, "unknown": ["move"]}, "its own unknown move"),
])
def test_a_self_inflicted_death_says_so(tmp_path, ex, cause, how):
    run = tmp_path / "run"
    led = write(run, [death("Kelp", cause, "Route 119")])
    assert recap(run, ex, led)["dead"] == [f"Kelp (Wingull Lv 17): {how}, wild at Route 119"]


def test_an_older_death_reads_its_cause_from_the_faint_event(tmp_path, ex):
    run = tmp_path / "run"
    hit = {"hit": {"attacker": "Wild Heracross", "move": "Vine Whip"}}
    led = write(run, [("faint", hit, {"source": "tracker"}),
                      ("death", {"species": 1, "nickname": "Spray", "level": 2, "cause": {"opponent": 2},
                                 "cause_event": "e000001"}, {"source": "rules", "map_name": "Route 102"})])
    assert recap(run, ex, led)["dead"] == ["Spray (Wingull Lv 2): Wild Heracross's Vine Whip, unknown battle at Route 102"]


def test_no_state_json_yet_leaves_party_and_where_null_and_fills_the_rest(tmp_path, ex):
    run = tmp_path / "run"
    led = write(run, [note("plan", "go north"), story("We set out.")], state=False)
    out = recap(run, ex, led)
    assert out["party"] is None and out["where"] is None and out["pc"] is None
    assert out["as_of"] == "e000002" and out["notes"][0]["text"] == "go north"
    assert out["narrations"] == [{"id": "e000002", "text": "We set out."}]
    assert out["badges"] == 0 and out["next_boss"] == {"id": "roxanne-1", "name": "Roxanne"}


def test_last_stories_are_cut_at_150(tmp_path, ex):
    run = tmp_path / "run"
    led = write(run, [story("x" * 500), story("short")], state=False)
    out = recap(run, ex, led, narrations=1)
    assert out["narrations"] == [{"id": "e000002", "text": "short"}]
    assert recap(run, ex, led, narrations=2)["narrations"][0] == {"id": "e000001", "text": "x" * 150, "cut": True}
    q = write(tmp_path / "r2", [("user_help", {"qid": "q001", "question": "y" * 400, "kind": "other"}, {})], state=False)
    assert recap(tmp_path / "r2", ex, q)["open_questions"] == [{"qid": "q001", "kind": "other", "question": "y" * 150,
                                                                "cut": True}]
    assert "loose_notes" not in out


def test_a_dead_member_still_in_the_snapshot_is_marked_and_the_snapshot_says_its_age(tmp_path, ex):
    run = tmp_path / "run"
    mon = lambda n, hp: {"species": 1, "species_name": "Wingull", "nickname": n, "level": 9, "hp": hp, "max_hp": 30}  # noqa: E731
    led = write(run, [death("Kelp", HERA), story("ouch")], party=[mon("Kelp", 30), mon("Gale", 30)],
                state_as_of="e000001")
    out = recap(run, ex, led)
    assert out["as_of"] == "e000002" and out["state_as_of"] == "e000001"   # the snapshot is older than the log
    assert out["party"][0]["dead"] is True and "dead" not in out["party"][1]


def test_beaten_trainer_names_keep_the_last_ten_and_say_how_many_were_left_out(tmp_path, ex):
    run = tmp_path / "run"
    evs = []
    for i in range(12):
        evs += [("battle_start", {"kind": "trainer", "trainer": f"T{i}"}, {}), ("battle_end", {"outcome": "won"}, {})]
    out = recap(run, ex, write(run, evs, state=False))["trainers_beaten"]
    assert out == {"count": 12, "names": [f"T{i}" for i in range(2, 12)], "names_left_out": 2}


def test_beaten_trainers_whose_name_the_log_lacks_are_counted(tmp_path, ex):
    run = tmp_path / "run"
    evs = [("battle_start", {"kind": "trainer"}, {}), ("battle_end", {"outcome": "won"}, {}),
           ("battle_start", {"kind": "trainer", "trainer": "T1"}, {}), ("battle_end", {"outcome": "won"}, {})]
    out = recap(run, ex, write(run, evs, state=False))["trainers_beaten"]
    assert out == {"count": 2, "names": ["T1"], "names_unknown": 1}


def test_notes_are_capped_in_total_by_whole_newest_topics(tmp_path, ex):
    run = tmp_path / "run"
    led = write(run, [note(f"t{i}", "abcdefghijkl"[i] * 400) for i in range(12)], state=False)
    out = recap(run, ex, led)
    assert [n["topic"] for n in out["notes"]] == [f"t{i}" for i in range(11, 1, -1)]     # 10 x 400 = 4,000
    assert all(len(n["text"]) == 400 for n in out["notes"]) and out["notes_left_out"] == 2
    assert "notes_left_out" not in recap(tmp_path / "r2", ex, write(tmp_path / "r2", [note("a", "b")], state=False))


def test_worst_case_stays_under_10000_characters(tmp_path, ex):
    run = tmp_path / "run"
    evs = [note(f"topic-{i:02d}", "n" * 400) for i in range(20)]
    evs += [death(f"Mooring{i:02d}", HERA, "Mt. Pyre: Summit") for i in range(30)]
    evs += [story("s" * 2000) for _ in range(5)]
    evs += [("user_help", {"qid": f"q{i:03d}", "question": "q" * 1000, "kind": "puzzle"}, {}) for i in range(10)]
    for i in range(300):
        evs += [("battle_start", {"kind": "trainer", "trainer": f"PKMN TRAINER NUMBER{i:03d}"}, {}),
                ("battle_end", {"outcome": "won"}, {})]
    out = recap(run, ex, write(run, evs))
    assert out["trainers_beaten"]["count"] == 300 and out["notes_left_out"] == 10 and out["questions_left_out"] == 5
    assert [q["qid"] for q in out["open_questions"]] == [f"q{i:03d}" for i in range(5, 10)]    # the newest
    assert len(json.dumps(out)) <= 10_000, str({k: len(json.dumps(v)) for k, v in out.items()})


def test_size_bound_on_a_long_run(tmp_path, ex):
    run = tmp_path / "run"
    evs = []
    for i in range(40):
        evs.append(("encounter", {"area_key": f"route-{100 + i}", "uses_area": True, "family": 1}, {"source": "rules"}))
    for i in range(30):
        evs.append(death(f"Mon{i:02d}", HERA))
    for i in range(60):     # 25 topics, notes of about 100 characters (a note may hold 400)
        evs.append(note(f"topic-{i % 25:02d}", f"note {i}: " + "plan " * 18))
    for i in range(100):
        evs.append(story(f"story {i}: " + "word " * 100))
    for i in range(10):
        evs.append(("user_help", {"qid": f"q{i:03d}", "question": "how? " * 30, "kind": "puzzle"},
                    {"source": "claude"}))
    evs += [("turn", {"n": i}, {}) for i in range(9000 - len(evs))]
    led = write(run, evs)
    out = recap(run, ex, led)
    assert len(out["dead"]) == 30 and len(out["areas_used"]) == 40 and len(out["notes"]) == 20
    assert len(out["open_questions"]) == 5 and out["questions_left_out"] == 5 and len(out["narrations"]) == 5
    assert len(json.dumps(out)) <= 10_000, str({k: len(json.dumps(v)) for k, v in out.items()})


def _state(run, party, team=None):
    s = json.loads((run / "state.json").read_text())
    s["party"] = party
    if team is not None:
        s["team"] = team
    (run / "state.json").write_text(json.dumps(s))


def test_a_living_member_sharing_a_dead_ones_name_is_not_dead(tmp_path, ex):
    """round 3 live: a test-run copy named "Poochyena" died; the living lead of that name read dead."""
    run = tmp_path / "run"
    led = write(run, [death("Poochyena", HERA)])
    mon = lambda lv, hp: {"species": 1, "species_name": "Wingull", "nickname": "Poochyena", "level": lv, "hp": hp,  # noqa: E731
                          "max_hp": 30}
    _state(run, [mon(60, 30), mon(22, 0)], team=[{"nickname": "Poochyena", "dead": False},
                                                 {"nickname": "Poochyena", "dead": True}])
    party = recap(run, ex, led)["party"]
    assert "dead" not in party[0] and party[1]["dead"] is True and "matched_by" not in party[1]
    _state(run, [mon(60, 30)], team=[])         # no team written with it: by name, and it says so
    p = recap(run, ex, led)["party"][0]
    assert p["dead"] is True and p["matched_by"] == "name"


def test_an_unusable_gift_in_the_party_is_marked(tmp_path, ex):
    run = tmp_path / "run"
    led = write(run, [("gift", {"species": 2, "personality": 5, "nickname": "Anchor", "level": 9, "counts": False,
                                "why": "area already used", "usable": False}, {"source": "rules"})])
    _state(run, [{"species": 1, "species_name": "Wingull", "nickname": "Gale", "level": 12, "hp": 30, "max_hp": 34},
                 {"species": 2, "species_name": "Heracross", "nickname": "Anchor", "level": 9, "hp": 30, "max_hp": 30}])
    party = recap(run, ex, led)["party"]
    assert "unusable" not in party[0] and party[1]["unusable"] is True and party[1]["matched_by"] == "name"


def test_battle_info_names_a_beaten_trainer(tmp_path, ex):
    run = tmp_path / "run"
    evs = [("battle_start", {"kind": "trainer"}, {}),
           ("battle_info", {"battle_start": "e000001", "trainer": "Youngster Joey", "trainer_basis": "text"}, {}),
           ("battle_end", {"outcome": "won"}, {}),
           ("battle_start", {"kind": "trainer"}, {}), ("battle_end", {"outcome": "won"}, {})]
    out = recap(run, ex, write(run, evs, state=False))["trainers_beaten"]
    assert out == {"count": 2, "names": ["Youngster Joey"], "names_unknown": 1}


def test_a_grind_death_is_told_in_its_faints_battle(tmp_path, ex):
    """grind writes a death after the next battle's battle_start; its cause_event names the faint of the battle before."""
    run = tmp_path / "run"
    hit = {"hit": {"attacker": "Foe Geodude", "move": "Rock Throw"}, "battle_kind": "trainer"}
    led = write(run, [("battle_start", {"kind": "trainer"}, {}),
                      ("battle_info", {"battle_start": "e000001", "trainer": "Hiker Ed"}, {}),
                      ("faint", hit, {"source": "tracker"}),
                      ("battle_end", {"outcome": "won"}, {}),
                      ("battle_start", {"kind": "wild"}, {}),
                      ("death", {"species": 1, "nickname": "Spray", "level": 2, "cause": {"battle": "wild", "opponent": 2},
                                 "cause_event": "e000003"}, {"source": "rules", "map_name": "Route 102"})])
    assert recap(run, ex, led)["dead"] == ["Spray (Wingull Lv 2): Foe Geodude's Rock Throw, Hiker Ed at Route 102"]


def test_the_dead_are_read_slot_by_slot_and_a_shared_name_is_ambiguous(tmp_path, ex):
    run = tmp_path / "run"
    gift = lambda p, n: ("gift", {"species": 1, "personality": p, "nickname": n, "level": 9}, {"source": "rules"})  # noqa: E731
    died = lambda p, n: ("death", {**death(n, HERA)[1], "personality": p}, death(n, HERA)[2])  # noqa: E731 - its own key
    led = write(run, [gift(1, "Kelp"), gift(2, "Kelp"), gift(3, "Gale"), died(2, "Kelp"), died(3, "Gale")])
    mon = lambda n: {"species": 1, "species_name": "Wingull", "nickname": n, "level": 9, "hp": 9, "max_hp": 30}  # noqa: E731
    # a bad-checksum slot beside good ones: the good slots by key, the bad one by name
    _state(run, [mon("Kelp"), mon("Gale"), mon("Kelp")],
           team=[{"nickname": "Kelp", "dead": False}, {"bad_checksum": True}, {"nickname": "Kelp", "dead": True}])
    p = recap(run, ex, led)["party"]
    assert "dead" not in p[0] and "matched_by" not in p[0]
    assert p[1]["dead"] is True and p[1]["matched_by"] == "name"
    assert p[2]["dead"] is True and "matched_by" not in p[2]
    # no team: two Pokémon named Kelp, one dead: neither is called dead
    _state(run, [mon("Kelp"), mon("Kelp")], team=[])
    assert [x["dead"] for x in recap(run, ex, led)["party"]] == ["ambiguous", "ambiguous"]


def test_the_unusable_are_read_slot_by_slot(tmp_path, ex):
    run = tmp_path / "run"
    gift = lambda p, n, **k: ("gift", {"species": 2, "personality": p, "nickname": n, "level": 9, **k}, {"source": "rules"})  # noqa: E731
    led = write(run, [gift(5, "Anchor", usable=False, why="area already used"), gift(6, "Anchor")])
    mon = {"species": 2, "species_name": "Heracross", "nickname": "Anchor", "level": 9, "hp": 30, "max_hp": 30}
    _state(run, [mon, mon], team=[{"nickname": "Anchor", "dead": False, "unusable": False},
                                  {"nickname": "Anchor", "dead": False, "unusable": True}])
    p = recap(run, ex, led)["party"]
    assert "unusable" not in p[0] and p[1]["unusable"] is True and "matched_by" not in p[1]


def test_a_living_member_the_ledger_knows_under_a_dead_ones_name_is_not_called_dead(tmp_path, ex):
    """No team slot to read: a dead and a living Pokémon (two keys) share the name, so neither is called dead."""
    run = tmp_path / "run"
    led = write(run, [("catch", {"species": 1, "personality": 41, "nickname": "Poochyena", "level": 9}, {"source": "rules"}),
                      ("gift", {"species": 1, "personality": 43, "nickname": "Poochyena", "level": 9}, {"source": "rules"}),
                      ("gift", {"species": 1, "personality": 42, "nickname": None, "level": 9}, {"source": "rules"}),
                      ("death", {"personality": 41, "species": 1, "nickname": "Poochyena", "level": 9, "cause": HERA},
                       {"source": "rules"}),
                      ("death", {"personality": 7, "species": 1, "nickname": "WINGULL", "level": 9, "cause": HERA},
                       {"source": "rules"})])
    mon = lambda n: {"species": 1, "species_name": "Wingull", "nickname": n, "level": 9, "hp": 9, "max_hp": 30}  # noqa: E731
    _state(run, [mon("Poochyena"), mon("WINGULL")], team=[])
    p = recap(run, ex, led)["party"]
    assert p[0]["dead"] == "ambiguous"
    assert p[1]["dead"] == "ambiguous"      # gift 42 carries no nickname: it shows its species name, as the dead one did


# -- the cap in force with badges owned in a free order (D-539) ---------------------------------------------------
def _free_order(tmp_path, numbers, count=5, rules=None, caps=(10, 20, 30, 40, 50, 60, 70, 80)):
    """recap of a run with `count` confirmed badges and state.json's `badge_numbers` (... = the key is missing)."""
    ext, run = tmp_path / "ext", tmp_path / "run"
    ext.mkdir()
    (ext / "bosses.json").write_text(json.dumps({
        "segments": [{"id": f"badge-{n}", "kind": "badge", "badge": n, "cap": c, "boss": f"leader-{n}"}
                     for n, c in enumerate(caps, 1)],
        "bosses": [{"id": f"leader-{n}", "name": f"Leader{n}", "trainer": n, "segment": f"badge-{n}"}
                   for n in range(1, len(caps) + 1)]}))
    led = write(run, [("badge", {"badge": n}, {"source": "tracker"}) for n in range(1, count + 1)])
    if rules:
        (run / "rules.yaml").write_text(rules)
    if numbers is not ...:
        s = json.loads((run / "state.json").read_text())
        (run / "state.json").write_text(json.dumps({**s, "badge_numbers": numbers}))
    out = recap(run, Extracted(ext), led)
    assert out["badges"] == count
    return out["level_cap"], (out["next_boss"] or {}).get("id")


@pytest.mark.parametrize("owned, want", [
    ([1, 2, 3, 4, 7], (50, "leader-5")),        # the 7th leader beaten 5th: the badge count alone names leader-6
    ([7, 4, 3, 2, 1], (50, "leader-5")),        # the list's own order means nothing
    ([2, 3, 4, 5, 6], (10, "leader-1")),
    ([1, 2, 3, 4, 5], (60, "leader-6")),        # in order: as the count says
])
def test_badges_owned_out_of_order_show_the_lowest_unbeaten_cap_and_its_boss(tmp_path, owned, want):
    assert _free_order(tmp_path, owned) == want


def test_no_badge_yet_shows_the_lowest_cap_not_the_first_segment(tmp_path):
    assert _free_order(tmp_path, [], count=0, caps=(30, 10, 20)) == (10, "leader-2")


@pytest.mark.parametrize("numbers", [..., None, 5, "12347", {"1": True}, [], [1, 2, 3, 7], [1, 2, 3, 4, 7, 8],
                                     list(range(1, 9))],
                         ids=["missing", "null", "a-count", "text", "object", "empty", "stale", "longer", "all-flags"])
def test_badge_numbers_not_level_with_the_log_keep_the_counts_boss(tmp_path, numbers):
    assert _free_order(tmp_path, numbers) == (60, "leader-6")


def test_the_cap_rule_off_still_names_the_lowest_unbeaten_boss(tmp_path):
    assert _free_order(tmp_path, [1, 2, 3, 4, 7], rules="level_cap: {enabled: false}\n") == (None, "leader-5")


def test_every_badge_owned_has_no_next_boss(tmp_path):
    assert _free_order(tmp_path, [3, 1, 2], count=3, caps=(10, 20, 30)) == (None, None)


def test_a_partners_row_is_the_partners_never_dead_by_a_shared_name(tmp_path, ex):
    run = tmp_path / "run"
    led = write(run, [death("Gale", HERA)])
    m = {"species": 1, "species_name": "Wingull", "nickname": "Gale", "level": 9, "hp": 0, "max_hp": 30}
    _state(run, [m, m], team=[{"nickname": "Gale", "dead": True, "unusable": False}, {"nickname": "Gale", "partner": True}])
    ours, theirs = recap(run, ex, led)["party"]
    assert ours["dead"] is True and "partner" not in ours
    assert theirs["partner"] is True and not {"dead", "unusable", "matched_by"} & set(theirs)
