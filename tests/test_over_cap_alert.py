"""Note 668: a living party member over the level cap gets a plain warning on every tool result (soft: no refusal).

Odyssey-02 kept Argus (Lv 34, cap 33) for a whole stretch: `over_cap` named it, but no warning told the player to act.
D-569: the cap is checked before a boss battle; going over it during the capped boss battle is fine.
"""
import json

from tests.test_nuzlocke_engine import Sink, _own, env, make_engine, mon, st  # noqa: F401 - env is a fixture

CAP = 15            # env's first segment


def over_warnings(r, name):
    return [w for w in r["warnings"] if w.startswith(f"{name} is over the level cap")]


def _party():
    return [mon(1, 1, level=16, nick="Big"), mon(2, 10, level=12, nick="Low")]


def _assert_one(r, name, level, cap=CAP):
    (w,) = over_warnings(r, name)
    assert w.startswith(f"{name} is over the level cap ({level} > {cap})") and "`bench`" in w


def test_over_cap_member_is_warned_out_of_battle(env):
    eng, s = make_engine(env), Sink()
    party = _party()
    _own(eng, party)
    r = eng.after("walk_to", {}, {"status": "done"}, st(party=party), st(party=party), [], s)
    assert r["over_cap"] == ["Big"]
    _assert_one(r, "Big", 16)
    assert over_warnings(r, "Low") == []


def test_over_cap_warning_is_on_every_action_tool_in_and_out_of_battle(env):
    """Look tools (get_state, team, bag, pc) never go through `after` on the live server: action tools carry it."""
    eng, s = make_engine(env), Sink()
    party = _party()
    _own(eng, party)
    for tool in ("walk_to", "heal_at_center", "travel_to", "advance_dialog"):
        _assert_one(eng.after(tool, {}, {}, st(party=party), st(party=party), [], s), "Big", 16)
    b = st("battle", party=party, enemy=[mon(9, 10, level=3)])
    _assert_one(eng.after("battle_turn", {}, {}, b, b, [], s), "Big", 16)


def test_one_warning_per_over_cap_member(env):
    eng, s = make_engine(env), Sink()
    party = [mon(1, 1, level=16, nick="Big"), mon(2, 10, level=20, nick="Huge"), mon(3, 30, level=15, nick="At")]
    _own(eng, party)
    r = eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)
    _assert_one(r, "Big", 16)
    _assert_one(r, "Huge", 20)
    assert over_warnings(r, "At") == []                    # exactly at the cap is not over it


def test_no_over_cap_warning_when_nobody_is_over(env):
    eng, s = make_engine(env), Sink()
    party = [mon(1, 1, level=15, nick="At"), mon(2, 10, level=12, nick="Low")]
    _own(eng, party)
    r = eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)
    assert r["over_cap"] == [] and not any("over the level cap" in w for w in r["warnings"])
    b = st("battle", party=party, enemy=[mon(9, 10, level=3)])
    r = eng.after("battle_turn", {}, {}, b, b, [], s)
    assert not any("over the level cap" in w for w in r["warnings"])
    assert ("At is at the level cap (15): it must not gain a level; it is not known yet whether this game stops exp at "
            "the cap") in r["warnings"]     # the at-cap warning stays


def test_no_over_cap_warning_for_a_dead_member(env):
    eng, s = make_engine(env), Sink()
    party = [mon(1, 1, level=16, hp=0, nick="Fallen"), mon(2, 10, level=12, nick="Low")]
    _own(eng, party)
    r = eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)
    assert over_warnings(r, "Fallen") == []


def test_no_over_cap_warning_once_the_run_is_over(env):
    eng, s = make_engine(env), Sink()
    party = _party()
    _own(eng, party)
    eng.ledger.run_over = True
    r = eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)
    assert over_warnings(r, "Big") == []


def test_no_over_cap_warning_when_the_cap_is_unknown(env):
    eng, s = make_engine(env), Sink()
    party = _party()
    _own(eng, party)
    eng.cap = lambda badges, owned=None: None
    r = eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)
    assert r["cap"] is None and over_warnings(r, "Big") == []


def test_over_cap_is_soft_no_tool_is_refused(env):
    eng, s = make_engine(env), Sink()
    party = _party()
    _own(eng, party)
    for tool in ("walk_to", "get_state", "heal_at_center", "travel_to"):
        assert eng.check(tool, {}, st(party=party)) is None
    b = st("battle", party=party, enemy=[mon(9, 10, level=3)])
    assert eng.check("battle_turn", {"move": 1}, b) is None
    r = eng.after("walk_to", {}, {"status": "done"}, st(party=party), st(party=party), [], s)
    assert "status" not in r                               # the tool's own status is left as it is
    _assert_one(r, "Big", 16)


# -- D-569: going over the cap during the capped boss battle is fine ------------------------------------------------
def _boss_env(env):
    ext, _ = env
    (ext / "bosses.json").write_text(json.dumps({
        "segments": [{"id": "badge-1", "kind": "badge", "badge": 1, "cap": 15, "boss": "roxanne-1"},
                     {"id": "badge-2", "kind": "badge", "badge": 2, "cap": 19, "boss": "brawly-2"},
                     {"id": "badge-3", "kind": "badge", "badge": 3, "cap": 24, "boss": "wattson-3"}],
        "bosses": [{"id": "roxanne-1", "name": "Roxanne", "class_name": "Leader", "trainer": 1},
                   {"id": "brawly-2", "name": "Brawly", "class_name": "Leader", "trainer": 2},
                   {"id": "wattson-3", "name": "Wattson", "class_name": "Leader", "trainer": 3}]}))
    return make_engine(env)


def _trainer_battle(eng, s, party, trainer, trainer_id):
    enemy = [mon(9, 10, level=14), mon(8, 30, level=15)]
    start = {"id": "e1", "type": "battle_start",
             "data": {"kind": "trainer", "trainer": trainer, "trainer_id": trainer_id, "opponent": []}}
    eng.after("battle_turn", {}, {}, st(party=party), st("battle", party=party, enemy=enemy), [start], s)
    return st("battle", party=party, enemy=enemy)


def test_no_over_cap_warning_during_the_capped_boss_battle(env):
    """Big levels to 16 mid-battle against Roxanne, the boss whose cap (15) this is: no over-cap warning."""
    eng, s = _boss_env(env), Sink()
    party = [mon(1, 1, level=15, nick="Big"), mon(2, 10, level=12, nick="Low")]
    _own(eng, party)
    b = _trainer_battle(eng, s, party, "LEADER ROXANNE", 1)
    assert eng.state_cap(b) == 15
    party[0].level = 16                                     # the level-up inside the boss battle
    r = eng.after("battle_turn", {"move": 1}, {}, b, b, [], s)
    assert r["over_cap"] == ["Big"] and over_warnings(r, "Big") == []


def test_over_cap_warning_in_a_plain_trainer_battle(env):
    """Any other trainer battle is no boss battle: the over-cap warning stands."""
    eng, s = _boss_env(env), Sink()
    party = [mon(1, 1, level=15, nick="Big"), mon(2, 10, level=12, nick="Low")]
    _own(eng, party)
    b = _trainer_battle(eng, s, party, "YOUNGSTER JOEY", 50)
    party[0].level = 16
    _assert_one(eng.after("battle_turn", {"move": 1}, {}, b, b, [], s), "Big", 16)


def test_over_cap_warning_in_a_later_segments_boss_battle(env):
    """Brawly's battle while the cap is still Roxanne's (no badge yet): not the capped boss, so the warning stands."""
    eng, s = _boss_env(env), Sink()
    party = [mon(1, 1, level=16, nick="Big"), mon(2, 10, level=12, nick="Low")]
    _own(eng, party)
    b = _trainer_battle(eng, s, party, "LEADER BRAWLY", 2)
    _assert_one(eng.after("battle_turn", {"move": 1}, {}, b, b, [], s), "Big", 16)


def _won_boss(eng, s, party, before_level, after_level):
    """Roxanne's battle, Big at `before_level`, levels to `after_level` inside it, then the won battle_end (no badge yet)."""
    party[0].level = before_level
    b = _trainer_battle(eng, s, party, "LEADER ROXANNE", 1)
    party[0].level = after_level
    end = {"id": "e2", "type": "battle_end", "data": {"outcome": "won"}}
    return eng.after("battle_turn", {"move": 1}, {}, b, st(party=party), [end], s)


def test_no_over_cap_warning_on_the_boss_winning_call_before_the_badge(env):
    """Seaglass: the badge comes one call after battle_end. That call's battle is closed but the cap is still the boss's:
    a level gained inside the capped boss battle is fine (D-569), so no warning and no rule_note over_cap."""
    eng, s = _boss_env(env), Sink()
    party = [mon(1, 1, level=15, nick="Big"), mon(2, 10, level=12, nick="Low")]
    _own(eng, party)
    r = _won_boss(eng, s, party, 15, 16)
    assert over_warnings(r, "Big") == []
    assert [c for c in s.of("rule_note") if c[1].get("note") == "over_cap"] == []
    r = eng.after("advance_dialog", {}, {}, st(party=party), st(party=party, badges=1), [], s)   # the badge: cap 19
    assert r["cap"] == 19 and r["over_cap"] == [] and over_warnings(r, "Big") == []


def test_over_cap_warning_returns_when_still_over_the_new_cap_after_the_badge(env):
    eng, s = _boss_env(env), Sink()
    party = [mon(1, 1, level=15, nick="Big"), mon(2, 10, level=12, nick="Low")]
    _own(eng, party)
    _won_boss(eng, s, party, 15, 20)
    r = eng.after("advance_dialog", {}, {}, st(party=party), st(party=party, badges=1), [], s)
    assert r["cap"] == 19
    _assert_one(r, "Big", 20, cap=19)


def test_over_cap_warning_stays_when_a_plain_trainer_battle_ends(env):
    """A won battle against a plain trainer that left someone over the cap: the warning and the rule_note stand."""
    eng, s = _boss_env(env), Sink()
    party = [mon(1, 1, level=15, nick="Big"), mon(2, 10, level=12, nick="Low")]
    _own(eng, party)
    b = _trainer_battle(eng, s, party, "YOUNGSTER JOEY", 50)
    party[0].level = 16
    end = {"id": "e2", "type": "battle_end", "data": {"outcome": "won"}}
    r = eng.after("battle_turn", {"move": 1}, {}, b, st(party=party), [end], s)
    _assert_one(r, "Big", 16)
    assert [c for c in s.of("rule_note") if c[1].get("note") == "over_cap"] != []


# -- the warning follows the run's rule (Rules.over_cap) -----------------------------------------------------------
def test_over_cap_warning_follows_a_rule_other_than_bench(env):
    eng, s = make_engine(env, level_cap={"over_cap": "warn"}), Sink()
    assert eng.rules.over_cap == "warn"
    party = _party()
    _own(eng, party)
    r = eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)
    assert r["over_cap"] == ["Big"]
    assert not any("`bench`" in w or "bench it" in w for w in r["warnings"])
