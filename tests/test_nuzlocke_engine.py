import json
from types import SimpleNamespace as NS

import pytest
import yaml

from pipeline.nuzlocke.engine import RulesEngine
from pipeline.nuzlocke.ledger import UNUSABLE_GIFT, RunLedger
from pipeline.nuzlocke.rules import load_rules

# species: 1 Bulbasaur line (1,2), 10 Pidgey, 20 Nincada, 21 Shedinja (Nincada evo), 30 Rattata
EVO_SHED = 0x0D  # placeholder replaced below


def _species():
    from pipeline.rom.evo_methods import EVO_LEVEL_SHEDINJA
    def sp(name, fam, evos=()):
        return {"name": name, "family": fam, "evolutions": list(evos), "types": [], "base": {},
                "abilities": [], "catch_rate": 45}
    return {
        "1": sp("Bulbasaur", 1, [{"method": 4, "param": 16, "target": 2}]),
        "2": sp("Ivysaur", 1),
        "10": sp("Pidgey", 10),
        "20": sp("Nincada", 20, [{"method": 13, "param": 20, "target": 22},
                                 {"method": EVO_LEVEL_SHEDINJA, "param": 20, "target": 21}]),
        "21": sp("Shedinja", 20),
        "22": sp("Ninjask", 20),
        "30": sp("Rattata", 30),
    }


@pytest.fixture
def env(tmp_path):
    ext = tmp_path / "extracted"
    ext.mkdir()
    (ext / "areas.json").write_text(json.dumps({"areas": [
        {"id": "route-101", "name": "Route 101", "maps": ["0.16"]},
        {"id": "route-102", "name": "Route 102", "maps": ["0.17", "1.1"]}]}))
    (ext / "bosses.json").write_text(json.dumps({"segments": [
        {"cap": 15}, {"cap": 19}, {"cap": 24}]}))
    (ext / "species.json").write_text(json.dumps(_species()))
    run = tmp_path / "run"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({"status": "active", "ended": None}))
    return ext, run


def make_engine(env, **rules):
    ext, run = env
    (run / "rules.yaml").write_text(yaml.safe_dump(rules))
    return RulesEngine(run, load_rules(run), ext)


def mon(pers, species=1, level=5, hp=20, nick="", shiny=False):
    return NS(personality=pers, species=species, level=level, hp=hp, max_hp=20, nickname=nick,
              shiny=shiny, is_egg=False)


def st(mode="overworld", map_=(0, 16), party=(), enemy=None, badges=0):
    return NS(mode=mode, map_group=map_[0], map_num=map_[1], party=list(party), enemy_party=enemy,
              badges=list(range(1, badges + 1)), frame=1, x=0, y=0)


class Sink:
    def __init__(self):
        self.calls, self.n = [], 0

    def __call__(self, type_, data, *, state, shot=False, milestone=None):
        self.n += 1
        self.calls.append((type_, data, shot, milestone))
        return f"e{self.n:06d}"

    def types(self):
        return [c[0] for c in self.calls]

    def of(self, t):
        return [c for c in self.calls if c[0] == t]


PARTY = [mon(100, 1, 5)]


def wild(eng, sink, species=10, map_=(0, 16), shiny=False, tool="walk_to", args=None, pers=500, party=PARTY):
    enemy = [mon(pers, species, 3, shiny=shiny)]
    before = st(party=party, map_=map_)
    after = st("battle", map_, party, enemy)
    ev = {"id": "e9", "type": "battle_start", "data": {"kind": "wild", "opponent": [], "party": []}}
    return eng.after(tool, args or {}, {}, before, after, [ev], sink)


def end(eng, sink, outcome, map_=(0, 16), party=PARTY, after_party=None):
    before = st("battle", map_, party, [mon(500, 10)])
    after = st(map_=map_, party=after_party if after_party is not None else party)
    ev = {"id": "e9", "type": "battle_end", "data": {"outcome": outcome}}
    return eng.after("battle_turn", {}, {}, before, after, [ev], sink)


def test_first_wild_counts_then_area_used(env):
    eng, s = make_engine(env), Sink()
    r = wild(eng, s)
    enc = s.of("encounter")[0][1]
    assert enc["verdict"] == "counts" and enc["area_id"] == "route-101" and r["verdict"] == "counts"
    end(eng, s, "won")
    assert s.of("encounter_end")[0][1]["outcome"] == "fainted"
    wild(eng, s, species=30)
    assert s.of("encounter")[1][1]["verdict"] == "area_used"


def test_interior_map_belongs_to_area(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s, map_=(1, 1))
    assert s.of("encounter")[0][1]["area_id"] == "route-102"


def test_dupe_does_not_use_area(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s, species=1)
    end(eng, s, "caught")
    wild(eng, s, species=2, map_=(0, 17))
    assert s.of("encounter")[1][1]["verdict"] == "dupe"
    wild(eng, s, species=10, map_=(0, 17))
    assert s.of("encounter")[2][1]["verdict"] == "counts"


def test_shiny_overrides_dupes_and_used_area(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s, species=1)
    end(eng, s, "caught")
    wild(eng, s, species=2, shiny=True)  # dupe and used area
    assert s.of("encounter")[1][1]["verdict"] == "shiny"
    assert eng.check("catch", {}, st("battle")) is None


def test_separate_fishing_surf(env):
    eng, s = make_engine(env, encounters={"separate_fishing_surf": True}), Sink()
    wild(eng, s, species=10, tool="find_encounter")
    end(eng, s, "won")
    wild(eng, s, species=30, tool="use_item", args={"item": "Old Rod"})
    assert s.of("encounter")[1][1]["method"] == "rod"
    assert s.of("encounter")[1][1]["verdict"] == "counts"
    end(eng, s, "won")
    wild(eng, s, species=30, tool="use_item", args={"item": "Old Rod"})
    assert s.of("encounter")[2][1]["verdict"] == "area_used"


def test_no_area(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s, map_=(9, 9))
    e = s.of("encounter")[0][1]
    assert e["verdict"] == "no_area" and "areas.json" in e["why"]
    end(eng, s, "won", map_=(9, 9))
    wild(eng, s, map_=(9, 9))
    e2 = s.of("encounter")[1][1]
    assert e2["verdict"] == "area_used" and "no area" in e2["why"]
    assert "area_used" in eng.check("catch", {}, st("battle"))
    wild(eng, s, map_=(9, 8))  # another area-less map is its own slot
    assert s.of("encounter")[2][1]["verdict"] == "no_area"


@pytest.mark.parametrize("raw,mapped", [("won", "fainted"), ("ran", "ran"), ("foe_fled", "fled"),
                                        ("caught", "caught"), ("lost", "lost")])
def test_encounter_end_outcome_mapped(env, raw, mapped):
    eng, s = make_engine(env, whiteout="continue_with_penalty"), Sink()
    wild(eng, s)
    end(eng, s, raw)
    assert s.of("encounter_end")[0][1] == {"encounter": "e000001", "outcome": mapped}


def test_wild_foe_fled_spends_the_area(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s)
    end(eng, s, "foe_fled")                  # D-178: a wild Roar or Whirlwind ends the area's one chance
    wild(eng, s, pers=600)
    assert s.of("encounter")[1][1]["verdict"] == "area_used"


def test_catch_event_with_milestone(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s, species=10, pers=777)
    end(eng, s, "caught")
    name, data, shot, ms = s.of("catch")[0]
    assert ms == "catch" and shot and data["personality"] == 777 and data["encounter"] == "e000001"
    assert data["family"] == 10 and data["nickname"] is None


def test_raw_press_catch_of_a_dupe_is_noted_illegal(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s, species=1)
    end(eng, s, "caught")
    # a counting catch: no note (the unnamed starter's nickname_missing aside)
    assert not [c for c in s.of("rule_note") if c[1]["note"] != "nickname_missing"]
    wild(eng, s, species=2, map_=(0, 17), pers=600)   # dupe; caught through press_buttons
    end(eng, s, "caught", map_=(0, 17))
    assert len(s.of("catch")) == 2                    # the Pokemon is still owned
    notes = [c[1] for c in s.of("rule_note") if c[1]["note"] != "nickname_missing"]
    enc_id = f"e{s.types().index('encounter', 1) + 1:06d}"
    assert notes == [{"note": "illegal_catch", "verdict": "dupe", "encounter": enc_id,
                      "species": 2, "personality": 600}]


def test_raw_press_catch_with_no_judged_encounter_is_noted_unjudged(env):
    eng, s = make_engine(env), Sink()
    end(eng, s, "caught")                             # no battle_start was judged
    assert [c[1] for c in s.of("rule_note")] == [{"note": "illegal_catch", "verdict": "unjudged", "encounter": None,
                                                  "species": 10, "personality": 500}]


def test_starter_gift_does_not_count_second_does(env):
    eng, s = make_engine(env), Sink()
    eng.after("interact", {}, {}, st(party=[]), st(party=[mon(1, 1)]), [], s)
    assert s.of("gift")[0][1]["counts"] is False and s.of("gift")[0][1]["why"] == "starter"
    eng.after("interact", {}, {}, st(party=[mon(1)]), st(party=[mon(1), mon(2, 10)]), [], s)
    assert s.of("gift")[1][1]["counts"] is True
    wild(eng, s, species=30, party=[mon(1), mon(2, 10)])
    assert s.of("encounter")[0][1]["verdict"] == "area_used"


def test_gift_in_used_area_and_rule_off(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s)
    end(eng, s, "won")
    eng.after("interact", {}, {}, st(party=PARTY), st(party=PARTY + [mon(2, 10)]), [], s)
    g = s.of("gift")[-1][1]                      # [0] is PARTY's starter, first seen at the battle start
    assert g["counts"] is False and g["why"] == "area already used"
    eng2, s2 = make_engine(env, encounters={"static_and_gift_count": False}), Sink()
    eng2.after("interact", {}, {}, st(party=PARTY), st(party=PARTY + [mon(3, 10)]), [], s2)
    assert s2.of("gift")[-1][1]["counts"] is False and s2.of("gift")[-1][1]["why"] == "static_and_gift_count is off"


def test_gift_after_an_unknown_method_encounter_does_not_count(env):
    """separate_fishing_surf: a used `<area>:unknown` blocks every slot of the area, the gift's static slot too (D-133)."""
    eng, s = make_engine(env, encounters={"separate_fishing_surf": True}), Sink()
    wild(eng, s, species=10, tool="use_item", args={})
    assert s.of("encounter")[0][1]["area_key"].endswith(":unknown")
    end(eng, s, "won")
    eng.after("interact", {}, {}, st(party=PARTY), st(party=PARTY + [mon(2, 10)]), [], s)
    g = s.of("gift")[-1][1]
    assert g["counts"] is False and g["why"] == "area already used"


def test_starter_given_as_a_scripted_battle_starts_is_a_gift(env):
    """tides-01 e000185..e000224: Birch's bag puts Mudkip in an empty party and the rescue battle starts in the same
    call; the starter is a gift once (not Route 101's encounter), the cast shows it under its nickname."""
    from pipeline.run.cast import build_cast
    eng, s = make_engine(env), Sink()
    eng.bag_reader = lambda: {"Poké Balls": []}          # no balls yet (count_from: first_balls)
    mudkip, foe = mon(1100000011, 1, 5, nick="Mudkip"), [mon(1100000012, 30, 2)]
    eng.after("choose", {"option": 0}, {}, st("unknown", party=[]), st("unknown", party=[]), [], s)
    eng.after("press_buttons", {}, {}, st("unknown", party=[]), st("battle", party=[mudkip], enemy=foe),
              [{"id": "e000190", "type": "battle_start", "data": {"kind": "wild", "party": []}}], s)
    eng.after("battle_turn", {}, {}, st("battle", party=[mudkip], enemy=foe), st("battle", party=[mudkip], enemy=foe),
              [], s)
    end(eng, s, "won", party=[mudkip])
    eng.after("advance_dialog", {}, {}, st(party=[mudkip]), st("dialogue", (1, 4), [mudkip]), [], s)
    gifts = s.of("gift")
    assert len(gifts) == 1 and gifts[0][1]["personality"] == 1100000011
    assert gifts[0][1]["counts"] is False and gifts[0][1]["why"] == "starter"
    assert "route-101" not in {g[1]["area_key"] for g in gifts if g[1]["counts"]}
    log = [{"id": f"e{i:06d}", "type": c[0], "data": c[1]} for i, c in enumerate(s.calls, 1)]
    log.append({"id": "e000999", "type": "nickname", "data": {"personality": 1100000011, "name": "Tidepool",
                                                               "species": 1}})
    eng.ledger.apply(log[-1])
    members = build_cast(log, None)["members"]
    assert [(m["nickname"], m["status"]) for m in members.values()] == [("Tidepool", "party")]
    assert eng.ledger.party_mons[eng.ledger.key(mudkip)]["via"] == "gift"


def test_the_previous_saves_party_on_the_title_screen_is_never_a_gift(env):
    """tides-02 e000003: before NEW GAME the state still shows the old save's party (mode unknown)."""
    eng, s = make_engine(env), Sink()
    old = [mon(1100000013, 1, 9, nick="Hotwings"), mon(1100000014, 2, 2)]
    eng.after("press_buttons", {}, {}, st("unknown", party=old), st("unknown", party=old), [], s)
    assert s.of("gift") == [] and s.of("balls_received") == []


def test_gift_before_first_balls_does_not_use_the_area(env):
    eng, s = make_engine(env), Sink()
    eng.after("interact", {}, {}, st(party=[]), st(party=[mon(1, 1)]), [], s)       # starter
    eng.bag_reader = lambda: {"Poké Balls": []}
    eng.after("interact", {}, {}, st(party=[mon(1)]), st(party=[mon(1), mon(2, 10)]), [], s)
    assert s.of("gift")[1][1]["counts"] is False and "Poké Balls" in s.of("gift")[1][1]["why"]
    eng.bag_reader = lambda: {"Poké Balls": [{"name": "Poké Ball", "qty": 5}]}
    eng.after("interact", {}, {}, st(party=[mon(1), mon(2, 10)]), st(party=[mon(1), mon(2, 10), mon(3, 30)]), [], s)
    assert s.of("gift")[2][1]["counts"] is True and s.of("balls_received")


def test_static_in_used_area(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s)
    wild(eng, s, species=30, tool="interact")
    assert s.of("encounter")[1][1]["verdict"] == "area_used"
    eng2, s2 = make_engine(env, encounters={"static_and_gift_count": False}), Sink()
    wild(eng2, s2)
    wild(eng2, s2, species=30, tool="interact")
    assert s2.of("encounter")[1][1]["verdict"] == "counts"
    assert s2.of("encounter")[1][1]["uses_area"] is False


def test_shedinja_own_family(env):
    eng = make_engine(env)
    assert eng.families[21] == 21 and eng.families[20] == 20
    eng2 = make_engine(env, encounters={"shedinja": "evolve_only"})
    assert eng2.families[21] == eng2.families[20]


def test_shedinja_copy_is_its_own_pokemon(env):
    """CreateShedinja copies the evolving Nincada: Ninjask and Shedinja share one personality but are two Pokémon."""
    eng, s = make_engine(env), Sink()
    eng.after("interact", {}, {}, st(party=[]), st(party=[mon(7, 20, nick="Bug")]), [], s)       # starter Nincada
    eng.after("interact", {}, {}, st(party=[mon(7, 20, nick="Bug")]),                          # normal evolution
              st(party=[mon(7, 22, nick="Bug")]), [], s)
    assert len(s.of("gift")) == 1                       # Nincada -> Ninjask keeps its identity
    nin, shed = mon(7, 22, nick="Bug"), mon(7, 21, nick="SHEDINJA")
    eng.after("interact", {}, {}, st(party=[nin]), st(party=[nin, shed]), [], s)
    g = s.of("gift")[1][1]
    assert g["species"] == 21 and g["personality"] == 7      # Shedinja's arrival is logged as a new Pokémon
    assert len(eng.ledger.party_mons) == 2
    dead_shed = mon(7, 21, hp=0, nick="SHEDINJA")
    eng.after("battle_turn", {}, {}, st("battle", party=[nin, shed], enemy=[mon(9, 30)]),
              st("battle", party=[nin, dead_shed], enemy=[mon(9, 30)]),
              [{"id": "e000900", "type": "faint", "data": {"personality": 7, "target": {"species_id": 21}}}], s)
    d = s.of("death")
    assert len(d) == 1 and d[0][1]["species"] == 21      # Shedinja's faint (same personality) never kills Ninjask
    assert d[0][1]["cause_event"] == "e000900"
    assert not s.of("run_end")
    assert not eng._is_dead(nin) and eng._is_dead(dead_shed)
    assert eng.check("give_item", {"slot": 1, "item": "Potion"}, st(party=[nin, dead_shed])) is None
    assert eng.check("use_item", {"slot": 2, "item": "Revive"}, st(party=[nin, dead_shed])) is not None
    # a re-fold from disk gives the same answer
    events = [{"id": f"x{i}", "type": c[0], "data": c[1]} for i, c in enumerate(s.calls)]
    led = RunLedger.from_events(events, None, eng.families, eng.shed)
    assert led.key(nin) not in led.dead and led.key(dead_shed) in led.dead


@pytest.mark.parametrize("mode", ["evolution", "battle"])
def test_shedinja_after_battle_evolution_is_logged(env, mode):
    """Nincada evolves after a battle: the evolution call also emits battle_end, and Shedinja is still a gift."""
    eng, s = make_engine(env), Sink()
    eng.after("interact", {}, {}, st(party=[]), st(party=[mon(7, 20, nick="Bug")]), [], s)       # starter Nincada
    nin, shed = mon(7, 22, nick="Bug"), mon(7, 21)
    eng.after("battle_turn", {"evolution": "allow"}, {}, st(mode, party=[mon(7, 20, nick="Bug")], enemy=[mon(9, 30)]),
              st(party=[nin, shed]), [{"id": "e000500", "type": "battle_end", "data": {"outcome": "won"}}], s)
    eng.after("walk_to", {}, {}, st(party=[nin, shed]), st(party=[nin, shed]), [], s)
    g = s.of("gift")
    assert len(g) == 2 and g[1][1]["species"] == 21 and g[1][1]["personality"] == 7
    assert eng.ledger.key(shed) in eng.ledger.party_mons and len(eng.ledger.party_mons) == 2
    events = [{"id": f"x{i}", "type": c[0], "data": c[1]} for i, c in enumerate(s.calls)]
    assert RunLedger.from_events(events, None, eng.families, eng.shed).party_mons == eng.ledger.party_mons


def test_catch_in_battle_end_call_is_not_a_gift(env):
    eng, s = make_engine(env), Sink()
    eng.after("interact", {}, {}, st(party=[]), st(party=[mon(1, 1)]), [], s)
    eng.after("battle_turn", {}, {}, st("battle", party=[mon(1, 1)], enemy=[mon(9, 30)]),
              st(party=[mon(1, 1), mon(9, 30)]), [{"id": "e000500", "type": "battle_end", "data": {"outcome": "caught"}}], s)
    assert len(s.of("gift")) == 1


def test_old_log_without_shedinja_events_still_folds(env):
    eng = make_engine(env)
    events = [{"id": "e1", "type": "gift", "data": {"species": 20, "personality": 7, "nickname": "Bug"}},
              {"id": "e2", "type": "nickname", "data": {"personality": 7, "name": "Bug"}},
              {"id": "e3", "type": "death", "data": {"personality": 7}}]
    led = RunLedger.from_events(events, None, eng.families, eng.shed)
    assert led.key(mon(7, 22)) in led.dead and led.party_mons[7]["nickname"] == "Bug"


def test_death_once_per_personality(env):
    eng, s = make_engine(env), Sink()
    party = [mon(1, 1, hp=20), mon(2, 10, hp=20)]
    dead = [mon(1, 1, hp=0), mon(2, 10, hp=20)]
    eng.after("battle_turn", {}, {}, st("battle", party=party, enemy=[mon(9, 30)]),
              st("battle", party=dead, enemy=[mon(9, 30)]),
              [{"id": "e000900", "type": "faint", "data": {"personality": 1}}], s)
    eng.after("battle_turn", {}, {}, st("battle", party=dead), st("battle", party=dead), [], s)
    d = s.of("death")
    assert len(d) == 1 and d[0][3] == "death" and d[0][1]["personality"] == 1
    assert "opponent" not in d[0][1]["cause"] and "opponent" in d[0][1]["cause"]["unknown"]   # no hit: not the foe's lead
    assert not s.of("run_end")


def test_whiteout_ends_run(env):
    eng, s = make_engine(env), Sink()
    party = [mon(1, 1, hp=20)]
    dead = [mon(1, 1, hp=0)]
    eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=dead), [], s)
    assert "whiteout" in s.types() and s.of("run_end")[0][1]["status"] == "lost"
    assert json.loads((env[1] / "run.json").read_text())["status"] == "lost"
    assert "run_over" in eng.check("walk_to", {}, st())
    assert eng.check("step", {}, st()) == eng.check("walk_to", {}, st())
    assert "run_over" in eng.check("travel_to", {}, st())
    assert "run_over" in eng.check("save_game", {}, st())
    assert eng.check("get_state", {}, st()) is None


def test_an_egg_does_not_hold_off_a_whiteout(env):
    """Audit A11: the game whites out when every Pokémon but an Egg has fainted."""
    eng, s = make_engine(env), Sink()
    egg = NS(personality=9, species=10, level=1, hp=15, max_hp=15, nickname="EGG", shiny=False, is_egg=True)
    eng.after("battle_turn", {}, {}, st("battle", party=[mon(1, 1, hp=20), egg]),
              st("battle", party=[mon(1, 1, hp=0), egg]), [], s)
    assert "whiteout" in s.types() and s.of("run_end")[0][1]["status"] == "lost"


def faints(*pers):
    return [{"id": f"e9{p:05d}", "type": "faint", "data": {"personality": p}} for p in pers]


def test_continue_with_penalty_logs_whiteout_only(env):
    eng, s = make_engine(env, whiteout="continue_with_penalty"), Sink()
    party = [mon(1, 1, hp=20), mon(2, 10, hp=20)]
    dead = [mon(1, 1, hp=0), mon(2, 10, hp=0)]
    eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=dead), faints(1, 2), s)
    assert s.of("whiteout") and s.of("run_end")  # nothing owned is alive
    assert "run_over" in eng.check("walk_to", {}, st())
    assert "run_over" in eng.check("travel_to", {}, st())


def test_penalty_whiteout_continues_when_owned_mon_alive(env):
    eng, s = make_engine(env, whiteout="continue_with_penalty"), Sink()
    # a caught mon known to the ledger but not in the party (boxed) is alive
    wild(eng, s, species=10, pers=900)
    end(eng, s, "caught", after_party=PARTY)
    party, dead = [mon(1, 1, hp=20)], [mon(1, 1, hp=0)]
    eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=dead), [], s)
    assert s.of("whiteout") and not s.of("run_end")
    assert eng.check("walk_to", {}, st()) is None


def test_all_owned_dead_ends_run_under_penalty(env):
    eng, s = make_engine(env, whiteout="continue_with_penalty"), Sink()
    two = [mon(1, hp=20), mon(2, 10, hp=20)]
    eng.after("battle_turn", {}, {}, st("battle", party=two), st("battle", party=[mon(1, hp=0), mon(2, 10, hp=20)]),
              faints(1), s)
    assert not s.of("run_end")
    eng.after("battle_turn", {}, {}, st("battle", party=two), st("battle", party=[mon(1, hp=20), mon(2, 10, hp=0)]),
              faints(2), s)
    assert len(s.of("run_end")) == 1


def test_all_party_dead_ends_run_even_when_revived(env):
    eng, s = make_engine(env), Sink()
    two = [mon(1, hp=20), mon(2, 10, hp=20)]
    eng.after("battle_turn", {}, {}, st("battle", party=two), st("battle", party=[mon(1, hp=0), mon(2, 10, hp=20)]),
              faints(1), s)
    assert not s.of("run_end")
    eng.after("battle_turn", {}, {}, st("battle", party=two), st("battle", party=[mon(1, hp=20), mon(2, 10, hp=0)]),
              faints(2), s)
    assert len(s.of("run_end")) == 1 and s.of("run_end")[0][1]["why"] == "all party Pokémon dead"
    eng.after("walk_to", {}, {}, st(party=two), st(party=two), [], s)
    assert len(s.of("run_end")) == 1


def test_check_catch(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s)
    assert eng.check("catch", {}, st("battle")) is None  # counts
    end(eng, s, "won")
    wild(eng, s, species=30)
    msg = eng.check("catch", {}, st("battle"))
    assert msg and "area_used" in msg
    end(eng, s, "won")
    # trainer battle
    ev = {"id": "e50", "type": "battle_start", "data": {"kind": "trainer", "opponent": []}}
    eng.after("walk_to", {}, {}, st(), st("battle", enemy=[mon(8, 30)]), [ev], s)
    assert "trainer" in eng.check("catch", {}, st("battle"))


def test_catch_with_a_banned_ball_is_refused(env):
    eng, s = make_engine(env, banned_items=["Master Ball"]), Sink()
    wild(eng, s)
    assert eng.check("catch", {"ball": "Master Ball"}, st("battle")) == (
        "rule_blocked: Master Ball is banned by this run's rules (banned_items)")
    assert eng.check("catch", {"ball": "Poké Ball"}, st("battle")) is None


def test_catch_without_a_verdict_judges_the_encounter_now(env):
    eng, s = make_engine(env), Sink()
    eng.battle_kind_reader = lambda: "wild"
    wild(eng, s)
    end(eng, s, "caught")                             # route-101 used
    # a wild battle on the same area whose encounter was never written
    in_battle = st("battle", (0, 16), PARTY, [mon(501, 30, 3)])
    assert "rule_check_failed" in eng.check("catch", {}, in_battle)      # no emitter: refuse
    msg = eng.check("catch", {}, in_battle, s)
    assert msg and "area_used" in msg
    enc = s.of("encounter")[-1][1]
    assert enc["verdict"] == "area_used" and enc["species"] == 30 and eng.ledger.open_encounter["verdict"] == "area_used"
    # a fresh area: judged, logged, allowed, and the battle end closes it with a catch
    eng2, s2 = make_engine(env), Sink()
    eng2.battle_kind_reader = lambda: "wild"
    assert eng2.check("catch", {}, st("battle", (0, 17), PARTY, [mon(502, 30, 3)]), s2) is None
    assert s2.of("encounter")[0][1]["verdict"] == "counts"
    end(eng2, s2, "caught", map_=(0, 17))
    assert s2.of("catch")[0][1]["species"] == 30


def test_late_judge_decides_trainer_or_wild_first(env):
    """No battle_start was applied: the battle's kind is read before anything is judged. A trainer battle (even with
    one Pokémon) or an unreadable kind never touches the area."""
    eng, s = make_engine(env), Sink()
    one = st("battle", (0, 16), PARTY, [mon(501, 30, 3)])
    eng.battle_kind_reader = lambda: "trainer"
    assert "trainer" in eng.check("catch", {}, one, s)
    eng.battle_kind_reader = lambda: None
    assert "rule_check_failed" in eng.check("catch", {}, one, s)
    def boom():
        raise RuntimeError("no screen")
    eng.battle_kind_reader = boom
    assert "rule_check_failed" in eng.check("catch", {}, one, s)
    assert not s.of("encounter") and not eng.ledger.areas_used


def test_late_judge_with_an_unknown_method_blocks_every_slot(env):
    """separate_fishing_surf: a late verdict whose method is unknown is judged against every slot of the area, and once
    it uses the area no other slot opens."""
    eng, s = make_engine(env, encounters={"separate_fishing_surf": True}), Sink()
    eng.battle_kind_reader = lambda: "wild"
    wild(eng, s, species=10, tool="find_encounter")                     # route-101 land used
    end(eng, s, "won")
    msg = eng.check("catch", {}, st("battle", (0, 16), PARTY, [mon(501, 30, 3)]), s)
    assert msg and "area_used" in msg
    end(eng, s, "won")
    eng2, s2 = make_engine(env, encounters={"separate_fishing_surf": True}), Sink()
    eng2.battle_kind_reader = lambda: "wild"
    assert eng2.check("catch", {}, st("battle", (0, 16), PARTY, [mon(502, 30, 3)]), s2) is None   # unused: counts
    end(eng2, s2, "won")
    wild(eng2, s2, species=1, tool="use_item", args={"item": "Old Rod"})
    assert s2.of("encounter")[-1][1]["verdict"] == "area_used"         # the unknown slot blocked the rod slot


def test_late_judge_keeps_the_method_of_the_call_that_started_the_battle(env):
    """static_and_gift_count off: a static battle (interact) whose foe was unread at battle_start is judged late as a
    static, by the same code as the normal path."""
    eng, s = make_engine(env, encounters={"static_and_gift_count": False}), Sink()
    wild(eng, s, tool="find_encounter")
    end(eng, s, "won")                                                   # route-101 used
    ev = {"id": "e70", "type": "battle_start", "data": {"kind": "wild", "opponent": [], "party": []}}
    eng.after("interact", {}, {}, st(party=PARTY), st("battle", (0, 16), PARTY, None), [ev], s)
    assert eng.check("catch", {}, st("battle", (0, 16), PARTY, [mon(503, 30, 50)]), s) is None
    enc = s.of("encounter")[-1][1]
    assert enc["method"] == "static" and enc["verdict"] == "counts" and not enc["uses_area"]


def _unknown_start(eng, s, enemy=None):
    ev = {"id": "e80", "type": "battle_start", "data": {"kind": None, "opponent": [], "party": []}}
    return eng.after("travel_to", {}, {}, st(party=PARTY), st("battle", (0, 16), PARTY, enemy or [mon(501, 30, 3)]), [ev], s)


def _refold(eng, s, ended=False):
    """The ledger re-folded from the file: the recorder writes battle_start (and battle_end) before the engine's events."""
    evs = [{"id": "e80", "type": "battle_start", "data": {"kind": None}}] + \
          ([{"id": "e9", "type": "battle_end", "data": {"outcome": "won"}}] if ended else []) + \
          [{"id": f"e{i + 1:06d}", "type": c[0], "data": c[1]} for i, c in enumerate(s.calls)]
    return RunLedger.from_events(evs, eng.area_of, eng.families)


def test_unknown_kind_is_never_guessed_wild_at_battle_start(env):
    """A one-foe battle of unread kind (started inside travel_to) does not burn the area at battle_start, and the
    in-memory ledger equals a re-fold of the file."""
    eng, s = make_engine(env), Sink()
    eng.battle_kind_reader = lambda: None
    _unknown_start(eng, s)
    assert not s.of("encounter") and not eng.ledger.areas_used
    assert vars(eng.ledger).keys() == vars(_refold(eng, s)).keys()
    for k in ("battle_kind", "battle_open", "open_encounter", "areas_used", "_trainer", "_lead"):
        assert getattr(eng.ledger, k) == getattr(_refold(eng, s), k), k
    # it turns out a trainer: the battle ends and the area is still unused
    eng.battle_kind_reader = lambda: "trainer"
    end(eng, s, "won")
    assert not s.of("encounter") and not eng.ledger.areas_used and not eng.ledger.battle_open


def test_unknown_kind_judged_once_the_kind_reads_wild(env):
    eng, s = make_engine(env), Sink()
    eng.battle_kind_reader = lambda: None
    _unknown_start(eng, s)
    eng.battle_kind_reader = lambda: "wild"
    end(eng, s, "won")                                  # KO'd: judged at battle_end, then closed
    enc = s.of("encounter")[0][1]
    assert enc["verdict"] == "counts" and enc["uses_area"] and enc["method"] == "unknown"
    assert s.of("encounter_end")[0][1]["outcome"] == "fainted" and "route-101" in eng.ledger.areas_used
    for k in ("battle_kind", "battle_open", "open_encounter", "areas_used"):
        assert getattr(eng.ledger, k) == getattr(_refold(eng, s, ended=True), k), k
    # read wild on a later turn: judged then, and a catch is allowed by that verdict
    eng2, s2 = make_engine(env), Sink()
    eng2.battle_kind_reader = lambda: None
    _unknown_start(eng2, s2, [mon(502, 30, 3)])
    eng2.battle_kind_reader = lambda: "wild"
    foe = st("battle", (0, 16), PARTY, [mon(502, 30, 3)])
    eng2.after("battle_turn", {}, {}, foe, foe, [], s2)
    assert s2.of("encounter")[0][1]["verdict"] == "counts"
    assert eng2.check("catch", {}, foe, s2) is None
    assert len(s2.of("encounter")) == 1


def test_late_end_of_unread_kind_is_not_judged_by_the_next_battle(env):
    """An unread-kind battle ends unseen; the next call starts a wild battle: its live kind and foe belong to the new
    battle, so the old one is not judged by them, and the new one is the area's first encounter."""
    eng, s = make_engine(env), Sink()
    eng.battle_kind_reader = lambda: None
    _unknown_start(eng, s)
    eng.battle_kind_reader = lambda: "wild"                 # the new battle's gBattleTypeFlags
    evs = [{"id": "e81", "type": "battle_end", "data": {"outcome": "won", "late": True}},
           {"id": "e82", "type": "battle_start", "data": {"kind": "wild", "opponent": [], "party": []}}]
    new = st("battle", (0, 16), PARTY, [mon(503, 10, 3)])
    eng.after("find_encounter", {}, {}, st(party=PARTY), new, evs, s)
    assert [d["verdict"] for _, d, _, _ in s.of("encounter")] == ["counts"]
    assert s.of("encounter")[0][1]["personality"] == 503
    assert eng.check("catch", {}, new, s) is None


def test_late_end_of_unread_kind_seen_from_the_overworld_is_judged(env):
    """A late battle_end read from the overworld: gBattleTypeFlags is still that battle's, so it is judged then."""
    eng, s = make_engine(env), Sink()
    eng.battle_kind_reader = lambda: None
    _unknown_start(eng, s)
    eng.battle_kind_reader = lambda: "wild"
    ev = {"id": "e81", "type": "battle_end", "data": {"outcome": "won", "late": True}}
    eng.after("walk_to", {}, {}, st(party=PARTY), st(party=PARTY, enemy=[mon(501, 30, 3)]), [ev], s)
    assert [d["verdict"] for _, d, _, _ in s.of("encounter")] == ["counts"]


def test_catch_without_a_verdict_and_no_readable_area_is_refused(env):
    eng, s = make_engine(env), Sink()
    no_map = st("battle", (None, None), PARTY, [mon(501, 30, 3)])
    assert "area could not be read" in eng.check("catch", {}, no_map, s)
    assert "could not be read" in eng.check("catch", {}, st("battle", (0, 16), PARTY, None), s)
    assert not s.calls


def test_check_dupe(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s, species=1)
    end(eng, s, "caught")
    wild(eng, s, species=2, map_=(0, 17))
    assert "dupe" in eng.check("catch", {}, st("battle"))


def test_badge_missed_on_an_unreadable_call_is_caught_up(env):
    """The call that earned a badge had its badges unread: the next readable read writes the missing badge event."""
    eng, s = make_engine(env), Sink()
    unread = NS(**{**vars(st(party=PARTY)), "badges": None})
    eng.after("interact", {}, {}, unread, st(party=PARTY, badges=2), [], s)       # `before` unread
    assert not s.of("badge")                                                    # a 2-badge jump on one read: wait
    eng.after("walk_to", {}, {}, unread, st(party=PARTY, badges=2), [], s)       # the second read agrees
    assert [d["badge"] for _, d, _, _ in s.of("badge")] == [1, 2] and eng.ledger.badges == 2
    eng.after("walk_to", {}, {}, st(party=PARTY, badges=2), st(party=PARTY, badges=2), [], s)
    assert len(s.of("badge")) == 2                                              # never twice
    eng.after("walk_to", {}, {}, st(party=PARTY, badges=2), unread, [], s)       # unread: no guess
    assert len(s.of("badge")) == 2 and eng.ledger.badges == 2


def test_badge_rise(env):
    eng, s = make_engine(env), Sink()
    eng.after("interact", {}, {}, st(party=PARTY, badges=0), st(party=PARTY, badges=1), [], s)
    name, data, shot, ms = s.of("badge")[0]
    assert data == {"badge": 1, "new_cap": 19} and ms == "badge" and shot


def test_grind_cap_uses_the_guarded_badge_count(env, monkeypatch):
    """A bad read showing all 8 badges cannot lift grind's cap above the ledger's (1 badge here)."""
    from pipeline import mcp_server
    eng, s = make_engine(env), Sink()
    eng.after("interact", {}, {}, st(party=PARTY, badges=0), st(party=PARTY, badges=1), [], s)
    assert eng.ledger.badges == 1
    monkeypatch.setitem(mcp_server._ctx, "recorder", NS(engine=eng))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st(party=PARTY, badges=8))
    assert mcp_server._level_cap_now() == 19


def test_over_cap_and_warning(env):
    eng, s = make_engine(env), Sink()
    party = [mon(1, 1, level=16, nick="Big"), mon(2, 10, level=14, nick="Near"), mon(3, 30, level=5)]
    _own(eng, party)                      # caught earlier: no gift (and no gift warning) on the walk below
    r = eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=party), [], s)
    assert r["cap"] == 15 and r["over_cap"] == ["Big"]
    assert any("Near" in w for w in r["warnings"])
    (big,) = [w for w in r["warnings"] if "Big" in w]                          # note 668: one warning names Big,
    assert big.startswith("Big is over the level cap (16 > 15)")                 # and it is the over-cap one
    r2 = eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)
    assert len(r2["warnings"]) == 1 and r2["warnings"][0].startswith("Big is over the level cap (16 > 15)")   # note 668


def test_cap_warning_says_at_the_cap_and_names_a_party_exp_share(env):
    eng, s = make_engine(env), Sink()
    party = [mon(1, 1, level=15, nick="Capped"), mon(2, 10, level=14, nick="Near")]
    r = eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=party), [], s)
    assert ("Capped is at the level cap (15): it must not gain a level"
            "; it is not known yet whether this game stops exp at the cap") in r["warnings"]
    assert "Near is within one level of the cap (15)" in r["warnings"]
    eng.exp_share_reader = lambda: {"have": True, "on": True, "kind": "party"}
    r = eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=party), [], s)
    capped = next(w for w in r["warnings"] if w.startswith("Capped"))
    assert "Exp. Share is on" in capped and "set_exp_share" in capped
    assert not any("Exp. Share" in w for w in r["warnings"] if w.startswith("Near"))
    eng.exp_share_reader = lambda: {"have": True, "on": True, "kind": "held"}
    r = eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=party), [], s)
    assert not any("Exp. Share" in w for w in r["warnings"])


def _growth_engine(env):
    ext, _ = env
    sp = _species()
    sp["1"]["growth_rate"] = "medium_fast"
    sp["30"]["exp_yield"] = 51
    (ext / "species.json").write_text(json.dumps(sp))
    return make_engine(env)


def test_cap_warnings_say_the_exp_left_to_the_next_level(env):
    """Item 91: the player had to call `team` to learn how far its capped Pokémon was from a level."""
    eng, s = _growth_engine(env), Sink()
    capped, near = mon(1, 1, level=15, nick="Capped"), mon(2, 1, level=14, nick="Near")
    capped.exp, near.exp = 15 ** 3 + 10, 14 ** 3        # medium fast: level n starts at n**3
    party = [capped, near]
    r = eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=party), [], s)
    assert (f"Capped is at the level cap (15): it must not gain a level ({16 ** 3 - 15 ** 3 - 10} exp to the next)"
            "; it is not known yet whether this game stops exp at the cap") in r["warnings"]
    assert f"Near is within one level of the cap (15) ({15 ** 3 - 14 ** 3} exp to the next)" in r["warnings"]


def test_cap_warning_leaves_the_exp_out_without_growth_data(env):
    eng, s = make_engine(env), Sink()                   # species 1 has no growth_rate here
    capped = mon(1, 1, level=15, nick="Capped")
    capped.exp = 4000
    r = eng.after("battle_turn", {}, {}, st("battle", party=[capped]), st("battle", party=[capped]), [], s)
    assert r["warnings"] == ["Capped is at the level cap (15): it must not gain a level"
                             "; it is not known yet whether this game stops exp at the cap"]


def test_cap_warning_with_a_party_exp_share_gives_this_foes_estimate(env):
    """Item 106 / A14: Seaglass (gen 9, soft cap halving at the cap). A Mudkip-like Lv 15 at cap 15 vs a wild Lv 8 foe
    (yield 54): the live run saw 12 exp as a benched holder; the engine cannot tell who was sent in, so it bounds the
    sent-in case, 24 (was 61). A Lucky Egg raises it 1.5x, a foreign OT id 1.7x more (language not read)."""
    ext, _ = env
    sp = _species()
    sp["1"]["growth_rate"] = "medium_fast"
    sp["30"]["exp_yield"] = 54
    (ext / "species.json").write_text(json.dumps(sp))
    (ext / "items.json").write_text(json.dumps({"470": {"id": 470, "name": "Lucky Egg", "pocket": "Items",
                                                        "hold_effect_name": "LUCKY_EGG"}}))
    (ext.parent / "profile.json").write_text(json.dumps({"layout": "expansion", "mechanics": {
        "gen": 9, "exp_cap": {"kind": "soft", "at_cap_divisor": 2, "proven_caps": [15], "below_cap_boost": False}}}))
    eng, s = make_engine(env), Sink()
    eng.exp_share_reader = lambda: {"have": True, "on": True, "kind": "party"}
    eng.ledger.battle_kind = "wild"
    capped = mon(1, 1, level=15, nick="Capped")
    capped.exp, capped.held_item, capped.ot_id, capped.friendship = 15 ** 3, 0, 7, 70
    b = st("battle", party=[capped], enemy=[mon(9, 30, level=8)])
    b.player_id = 7

    def says():
        return eng.after("battle_turn", {}, {}, b, b, [], s)["warnings"][0]
    w = says()
    assert "Exp. Share is on" in w and "KO-ing or catching this foe is expected to give it up to 24 exp" in w
    capped.held_item = 470
    assert "up to 36 exp" in says()                     # 86 halved at the cap, x 3/2 = 64, scaled to 36
    capped.held_item, capped.ot_id = 0, 8
    assert "up to 41 exp" in says()                     # traded: 43 x 17/10 = 73, scaled to 41
    eng.ledger.battle_kind = "trainer"                  # the estimate is grind's, for a wild foe only
    assert "KO-ing" not in says()


def test_cap_warning_is_on_a_catch_result_after_the_battle(env):
    eng, s = _growth_engine(env), Sink()
    capped = mon(1, 1, level=15, nick="Capped")
    capped.exp = 15 ** 3
    events = [{"type": "battle_end", "data": {"outcome": "caught"}}]
    r = eng.after("catch", {}, {}, st("battle", party=[capped]), st(party=[capped]), events, s)
    assert any(w.startswith("Capped is at the level cap (15)") and "exp to the next" in w for w in r["warnings"])
    # a walk whose battle ended in the call carries it too; a plain walk does not
    r = eng.after("walk_to", {}, {}, st("battle", party=[capped]), st(party=[capped]), events, s)
    assert any(w.startswith("Capped") for w in r["warnings"])
    assert eng.after("walk_to", {}, {}, st(party=[capped]), st(party=[capped]), [], s)["warnings"] == []


def _seaglass_catch(env, exp, share_on=False):
    """Seaglass rules (gen 9, halving at cap 15): Capped Lv 15 at the cap, Low Lv 5, a wild Lv 8 foe (yield 54)."""
    ext, _ = env
    sp = _species()
    sp["1"]["growth_rate"] = "medium_fast"
    sp["30"]["exp_yield"] = 54
    (ext / "species.json").write_text(json.dumps(sp))
    (ext.parent / "profile.json").write_text(json.dumps({"layout": "expansion", "mechanics": {
        "gen": 9, "exp_cap": {"kind": "soft", "at_cap_divisor": 2, "proven_caps": [15], "below_cap_boost": False}}}))
    eng = make_engine(env)
    eng.exp_share_reader = lambda: {"have": True, "on": share_on, "kind": "party"}
    eng.bag_reader = lambda: {}
    eng.ledger.battle_kind = "wild"
    capped, low = mon(1, 1, level=15, nick="Capped"), mon(2, 1, level=5, nick="Low")
    capped.exp, low.exp = exp, 125
    for m in (capped, low):
        m.held_item, m.ot_id, m.friendship = 0, 7, 70
    b = st("battle", party=[capped, low], enemy=[mon(9, 30, level=8)])
    b.player_id = 7
    return eng, b


def test_a_catch_that_can_pass_the_cap_is_named_with_its_numbers(env):
    """A catch gives exp as a KO does (gen 9): Capped, 10 exp short of Lv 16, can gain up to 24 from this foe."""
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    note = eng.exp_cap_note(b, battlers=[1])
    assert note["members"] == [{"name": "Capped", "level": 15, "cap": 15, "exp_to_next": 10, "gain_up_to": 24,
                                "from": "Rattata", "passes_cap": True}]
    assert "a catch gives exp as a KO does" in note["note"] and "catching is still allowed" in note["note"]
    assert "Switching it out now does not help" in note["note"]
    w = eng.after("battle_turn", {}, {}, b, b, [], Sink())["warnings"]
    assert w == ["a KO or catch next turn could take past the level cap (15): Capped (Lv. 15, up to 24 exp) "
                 "(details: battle_preview)"]                # the warning after a turn: battlers unknown
    # with the Exp. Share on a member not in front gains too: it is named, and the note says to switch the share off
    on = _seaglass_catch(env, 16 ** 3 - 10, share_on=True)[0].exp_cap_note(b, battlers=[2])
    assert on["members"][0]["name"] == "Capped" and "set_exp_share" in on["note"]
    assert [r["name"] for r in on["members"]] == ["Capped", "Low"] and not on["members"][1]["passes_cap"]


def test_a_catch_that_cannot_pass_the_cap_says_nothing(env):
    eng, b = _seaglass_catch(env, 15 ** 3)                  # 721 exp to Lv 16: 24 cannot reach it
    assert eng.exp_cap_note(b, battlers=[1]) is None
    assert not any("past the level cap" in w for w in eng.after("battle_turn", {}, {}, b, b, [], Sink())["warnings"])
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)             # the Exp. Share off and Low in front: Capped gains nothing
    assert eng.exp_cap_note(b, battlers=[2]) is None
    b.mode = "overworld"                                    # outside a battle: no note
    assert eng.exp_cap_note(b, battlers=[1]) is None


def test_exp_over_cap_in_a_trainer_battle(env):
    """The gym's case: share off, a member at the cap in front of a trainer's foe whose KO passes its exp to next."""
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    eng.ledger.battle_kind = "trainer"
    b.enemy_party = [mon(9, 30, level=8, hp=0), mon(10, 30, level=8)]     # the fainted lead is no longer a KO
    note = eng.exp_cap_note(b, battlers=[1])
    assert note["members"] == [{"name": "Capped", "level": 15, "cap": 15, "exp_to_next": 10, "gain_up_to": 24,
                                "from": "Rattata", "passes_cap": True}]     # gen 9: no trainer x1.5
    assert "catch" not in note["note"] and "Capped" in note["note"]
    started = eng.after("walk_to", {}, {}, st(party=b.party), b, [], Sink())["warnings"]
    assert any(w.startswith("a KO next turn could take past the level cap (15): Capped (Lv. 15, up to 24 exp)")
               for w in started)                            # the call in which the battle starts carries it
    b.enemy_party = [mon(9, 30, level=8, hp=0)]             # every foe down: nothing left to give exp
    assert eng.exp_cap_note(b, battlers=[1]) is None


def _cap_fight(env):
    """Capped, 10 exp short of passing the cap of 15 (gen 9, no known exp cap), and Low against a trainer's two foes."""
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    del eng._profile["mechanics"]["exp_cap"]
    eng.ledger.battle_kind = "trainer"
    b.enemy_party = [mon(9, 30, level=8), mon(10, 30, level=8)]
    return eng, b


def _cap_warnings(r):
    return [w for w in r["warnings"] if "level cap" in w]


def _cap_turn(text="", hits=()):
    return {"id": "e5", "type": "turn", "data": {"tool": "battle_turn", "text": text, "hits": list(hits)}}


def test_the_cap_warning_is_said_once_and_ends_once_the_game_is_read_to_stop_the_exp(env):
    eng, b = _cap_fight(env)
    turn = lambda e, text, s, **k: e.after("battle_turn", {}, {"reason": "turn"}, b, b, [_cap_turn(text, **k)], s)  # noqa: E731
    s = Sink()
    for text in ("", "Low gained 0 Exp. Points!", "Capped gained 10 Exp. Points!"):     # not a read stop at the cap
        r = turn(eng, text, s)
        (w,) = _cap_warnings(r)                         # one line, not two
        assert "Capped (Lv. 15, up to" in w and "not known yet" in w and not s.of("rule_note")
    assert not _cap_warnings(turn(eng, "Capped gained\n0 EXP. Points!", s))
    ((_, note, *_),) = s.of("rule_note")
    assert note == {"note": "exp_stops_at_cap", "level": 15, "stops": True}
    assert not _cap_warnings(turn(eng, "", s)) and eng.exp_cap_note(b) is None and len(s.of("rule_note")) == 1
    assert not _cap_warnings(eng.after("walk_to", {}, {}, st(party=b.party), b, [], s))      # the next battle's start

    # a restart folds the note from the log; the bench rule stays, and another cap needs its own evidence
    (env[1] / "events.jsonl").write_text(json.dumps({"id": "e000001", "type": "rule_note", "data": note}) + "\n")
    again = _cap_fight(env)[0]
    assert not _cap_warnings(turn(again, "", Sink()))
    b.party.append(mon(3, 1, level=16, nick="Big"))
    assert [w[:4] for w in _cap_warnings(turn(again, "", Sink()))] == ["Big "]
    b.party.pop()
    again.cap = lambda badges, owned=None: 16
    b.party[0].level = 16
    assert any(w.startswith("Capped is at the level cap (16)") for w in _cap_warnings(turn(again, "", Sink())))


def _told(r):
    return [w for w in r["warnings"] if "stops exp at the cap" in w and "not known" not in w]


def test_the_first_read_stop_is_told_once_and_never_after_a_restart(env):
    eng, b = _cap_fight(env)
    turn = lambda e, text, s: e.after("battle_turn", {}, {"reason": "turn"}, b, b, [_cap_turn(text)], s)  # noqa: E731
    s, page = Sink(), "Capped gained 0 Exp. Points!"
    assert [len(_told(turn(eng, t, s))) for t in ("", page, page, "")] == [0, 1, 0, 0]
    ((_, note, *_),) = s.of("rule_note")
    (env[1] / "events.jsonl").write_text(json.dumps({"id": "e000001", "type": "rule_note", "data": note}) + "\n")
    again = _cap_fight(env)[0]
    assert not _told(turn(again, page, Sink()))


def test_a_shared_exp_warning_says_not_known_unless_the_rom_only_cuts_the_exp(env):
    def says(**mech):
        eng, b = _seaglass_catch(env, 15 ** 3, share_on=True)       # far from the next level: no KO passes the cap
        eng._profile["mechanics"].update(mech)
        (w,) = [w for w in eng.after("battle_turn", {}, {}, b, b, [], Sink())["warnings"] if w.startswith("Capped")]
        return w
    assert "it is not known yet whether this game stops exp" in says(exp_cap={}) and "still gains" not in says(exp_cap={})
    assert "so it still gains exp from every battle" in says() and "not known" not in says()


def test_the_one_line_warning_names_everyone_at_risk(env):
    eng, b = _cap_fight(env)
    near = mon(3, 1, level=15, nick="Near")
    near.exp, near.held_item, near.ot_id, near.friendship = 16 ** 3 - 5, 0, 7, 70
    b.party.append(near)
    (w,) = _cap_warnings(eng.after("battle_turn", {}, {}, b, b, [], Sink()))
    assert "Capped (Lv. 15, up to" in w and "Near (Lv. 15, up to" in w and "Low" not in w


def test_a_read_gain_at_the_cap_is_still_known_after_a_restart(env):
    from copy import deepcopy
    eng, b = _cap_fight(env)
    a, s = deepcopy(b), Sink()
    a.party[0].exp += 5
    turn = lambda e, x, y, s: _cap_warnings(e.after("battle_turn", {}, {"reason": "turn"}, x, y, [_cap_turn()], s))  # noqa: E731
    assert "not known" not in turn(eng, b, a, s)[0]
    (env[1] / "events.jsonl").write_text("".join(json.dumps({"id": "n", "type": t, "data": d}) + "\n" for t, d, *_ in s.calls))
    assert "not known" not in turn(_cap_fight(env)[0], a, a, Sink())[0]


def test_a_stop_first_read_inside_a_grind_is_told_in_its_result(env):
    """As the recorder does it: one `after` per inner call, whose block grind drops, then one for the grind itself."""
    eng, b = _cap_fight(env)
    eng.after("battle_turn", {}, {"reason": "turn"}, b, b, [_cap_turn("Capped gained 0 Exp. Points!")], Sink())
    assert _told(eng.after("grind", {}, {"status": "done"}, b, b, [], Sink()))


def test_the_exp_note_counts_a_foe_as_what_it_can_copy_and_survives_an_unread_battle(env):
    eng, b = _seaglass_catch(env, 15 ** 3 + 600)                # 121 exp short of Lv 16; this foe alone pays 24
    eng.species[10]["exp_yield"] = 540
    assert eng.exp_cap_note(b) is None
    eng.exp_species_reader = lambda foes, team: [{30, 10} for _ in foes]
    assert eng.exp_cap_note(b)["members"][0]["gain_up_to"] == 238 and not hasattr(b.enemy_party[0], "exp_yield")

    def broken(foes, team):
        raise OSError("bridge")
    eng.exp_species_reader = broken
    assert eng.exp_cap_note(b) is None


def test_an_unread_exp_page_is_read_from_the_exp_after_a_ko(env):
    from copy import deepcopy
    ko = {"side": "you", "attacker": "Capped", "target": "Rattata", "hp_before": 4, "hp_after": 0}

    def says(capped=0, low=0, reason="turn", **hit):
        """Whether the cap warning stands after a turn in which the two gained this much."""
        eng, b = _cap_fight(env)
        a = deepcopy(b)
        a.party[0].exp += capped
        a.party[1].exp += low
        return bool(_cap_warnings(eng.after("battle_turn", {}, {"reason": reason}, b, a, [_cap_turn(hits=[ko | hit])], Sink())))

    assert not says(low=20)                     # the KO paid Low and not Capped, who took it
    assert says()                               # no one gained: the battle may give no EXP at all
    assert says(low=20, reason="stuck")         # the EXP may still be to come
    assert says(low=20, hp_after=3) and says(low=20, attacker="Low")
    assert says(low=20, capped=5)

    eng, b = _cap_fight(env)                    # a later gain at the cap takes the finding back, for good
    s, a = Sink(), deepcopy(b)
    a.party[0].exp += 5
    page = _cap_turn("Capped gained 0 Exp. Points!")
    assert not _cap_warnings(eng.after("battle_turn", {}, {}, b, b, [page], s))
    assert _cap_warnings(eng.after("battle_turn", {}, {}, b, a, [], s))
    assert _cap_warnings(eng.after("battle_turn", {}, {}, a, a, [page], s))
    assert [c[1]["stops"] for c in s.of("rule_note")] == [True, False]


def test_a_member_at_the_cap_the_exp_share_gives_nothing_ends_the_warning(env):
    """Arcas (at the cap, 4096 exp, never sent out) stayed there through KOs that paid the rest of the team."""
    from copy import deepcopy

    def says(share=True, fought=(3,), bench=30, capped=0, hp=20, hits=None):
        eng, b = _cap_fight(env)
        eng.exp_share_reader = lambda: {"have": True, "on": share, "kind": "party"}
        lead = mon(3, 1, level=5, nick="Atlas")
        lead.exp, lead.held_item, lead.ot_id, lead.friendship = 125, 0, 7, 70
        b.party[0].exp, b.party[0].hp = 4096 - 10, hp
        b.party.insert(0, lead)
        eng.ledger.fought = None if fought is None else set(fought)
        a = deepcopy(b)
        for m, n in zip(a.party, (60, capped, bench)):
            m.exp += n
        ko = {"side": "you", "attacker": "Atlas", "target": "POLIWAG", "hp_before": 2, "hp_after": 0}
        warned = bool(_cap_warnings(eng.after("battle_turn", {}, {"reason": "turn"}, b, a,
                                              [_cap_turn(hits=[ko] if hits is None else hits)], Sink())))
        return warned if hp else not warned and not eng._exp_stops     # a dead one gets no warning and proves no stop

    assert not says()
    assert says(share=False) and says(bench=0) and says(capped=5) and says(hp=0) and says(hits=[])
    assert says(fought=None) and says(fought=(3, 2))        # Low may have fought: its EXP is no Exp. Share's


def test_the_ledger_keeps_who_may_have_fought():
    led = RunLedger()
    p = [{"personality": i, "hp": hp} for i, hp in ((1, 0), (2, 9), (3, 9), (4, 9))]
    led.apply({"id": "e1", "type": "battle_start", "data": {"kind": "wild", "party": p}})
    led.apply({"id": "e2", "type": "turn", "data": {"action": {"move": 0}, "active": 4}})
    assert led.fought == {2, 3, 4}
    led.apply({"id": "e3", "type": "turn", "data": {"action": {"switch": 1}, "active": None}})
    assert led.fought is None


def _share_fight(env, action, active, share="party", **capped):
    """A logged battle: Atlas leads, Idle is second, Capped (at the cap) and Low are on the bench; Atlas's KO pays all but
    Capped. (engine, state after, whether the cap warning stands, the events in log order)"""
    from copy import deepcopy
    eng, b = _cap_fight(env)
    eng.exp_share_reader = lambda: {"have": True, "on": True, "kind": share}
    for k, v in ({"exp": 4096 - 10} | capped).items():
        setattr(b.party[0], k, v)
    for pers, nick in ((4, "Idle"), (3, "Atlas")):
        m = deepcopy(b.party[-1])
        m.personality, m.nickname = pers, nick
        b.party.insert(0, m)
    start = {"id": "e000001", "type": "battle_start", "data": {"kind": "trainer", "opponent": [], "party": [
        {"personality": m.personality, "species": m.species, "level": m.level, "hp": m.hp} for m in b.party]}}
    came = {"id": "e000002", "type": "turn", "data": {"tool": "battle_turn", "action": action, "active": active, "hits": []}}
    for e in (start, came):
        eng.ledger.apply(e)
    a = deepcopy(b)
    for m in a.party:
        m.exp += 0 if m.nickname == "Capped" else 30
    ko = _cap_turn(hits=[{"side": "you", "attacker": "Atlas", "target": "POLIWAG", "hp_before": 2, "hp_after": 0}])
    s = Sink()
    stands = bool(_cap_warnings(eng.after("battle_turn", {}, {"reason": "turn"}, b, a, [ko], s)))
    log = [start, came, ko] + [{"id": "n", "type": t, "data": d} for t, d, *_ in s.calls]
    return eng, a, stands, log


@pytest.mark.parametrize("action, active, kw, stands", [
    ({"move": 0}, 3, {}, False), ({"switch": 3}, 2, {}, True), ({"switch": 3}, None, {}, True),
    ({"move": 0}, 3, {"is_egg": True}, True), ({"move": 0}, 3, {"share": "held"}, True),
    ({"switch": 3}, 3, {}, True)],
    ids=["live-case", "sent-out", "sent-out-unread", "egg", "held-exp-share", "sent-out-then-dragged-back"])
def test_the_exp_share_evidence_needs_a_paid_member_that_never_fought(env, action, active, kw, stands):
    assert _share_fight(env, action, active, **kw)[2] is stands


def test_the_exp_share_evidence_is_the_same_after_a_refold_and_a_later_gain_withdraws_it(env):
    from copy import deepcopy
    eng, a, stands, log = _share_fight(env, {"move": 0}, 3)
    (env[1] / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    again = _cap_fight(env)[0]
    turn = lambda e, x, y, s: bool(_cap_warnings(e.after("battle_turn", {}, {"reason": "turn"}, x, y, [_cap_turn()], s)))  # noqa: E731
    assert not stands and again.ledger.fought == eng.ledger.fought == {3, 4}
    assert not turn(again, a, a, Sink())
    paid = deepcopy(a)
    next(m for m in paid.party if m.nickname == "Capped").exp += 5
    for e in (eng, again):
        s = Sink()
        assert turn(e, a, paid, s) and [c[1]["stops"] for c in s.of("rule_note")] == [False]
        assert turn(e, paid, paid, Sink())


def test_exp_over_cap_in_a_double_battle_lists_both_battlers(env):
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    eng.ledger.battle_kind = "trainer"
    assert [r["name"] for r in eng.exp_cap_note(b, battlers=[1, 2])["members"]] == ["Capped", "Low"]
    assert [r["name"] for r in eng.exp_cap_note(b, battlers=[1])["members"]] == ["Capped"]


def test_exp_over_cap_in_a_two_trainer_double_names_the_foes_on_the_field(env):
    """D-191 fault 10: Flint's Pidgeot and Edwardo's Aerodactyl on the field, not Flint's own two."""
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    eng.ledger.battle_kind = "trainer"
    b.battle_format = "double"
    gains = {21: 20, 22: 15, 23: 5, 24: 1}
    eng._exp_up_to = lambda m, f, state, cap, bag, trainer=False: gains[f.personality]
    b.enemy_party = [mon(21, 10), mon(22, 20), mon(23, 30), mon(24, 22)]      # trainer A: 21, 22; trainer B: 23, 24
    row = eng.exp_cap_note(b, battlers=[1, 21, 23])["members"][0]
    assert (row["from"], row["gain_up_to"]) == ("Pidgey and Rattata", 25)
    assert eng.exp_cap_note(b, battlers=[1])["members"][0]["from"] == "Pidgey and Nincada"   # field unread: top two


def test_boss_exp_bounds_the_whole_team_for_every_member(env):
    """Cap 33, a boss team of two Lv 33 foes bounded at 900 each: every member at or under the cap gets a row."""
    eng, _ = _seaglass_catch(env, 0)
    eng.ledger.battle_kind = None                                     # before the boss battle
    eng._exp_up_to = lambda m, f, state, cap, bag, trainer=False: 900
    eng.cap = lambda badges, owned=None: 33
    near, at, over, dead = (mon(1, 1, level=32, nick="Near"), mon(2, 1, level=33, nick="At"),
                            mon(3, 1, level=34, nick="Over"), mon(4, 1, level=20, hp=0, nick="Dead"))
    near.exp, at.exp, over.exp, dead.exp = 33 ** 3 - 100, 34 ** 3 - 100, 34 ** 3, 20 ** 3
    s = st(party=[near, at, over, dead])
    foes = [mon(9, 30, level=33), mon(10, 30, level=33)]
    r = eng.boss_exp(s, foes, double=False)
    assert r["members"] == [
        {"name": "Near", "level": 32, "cap": 33, "exp_to_next": 100, "gain_up_to": 1800, "passes_cap": False},
        {"name": "At", "level": 33, "cap": 33, "exp_to_next": 100, "gain_up_to": 1800, "passes_cap": True}]
    assert "upper bound" in r["note"] and "At" in r["note"] and "Near" not in r["note"]
    assert r["over_cap"] == [{"name": "Over", "level": 34, "cap": 33}] and "Over (Lv 34)" in r["note"]
    assert "over_cap" not in eng.boss_exp(st(party=[near, at]), foes, double=False)
    assert "both" in eng.boss_exp(s, foes, double=True)["note"]
    eng.cap = lambda badges, owned=None: None
    assert eng.boss_exp(s, foes, double=False) is None


def test_boss_exp_counts_the_trainer_factor_even_in_a_wild_battle(env):
    """Gen 6: the trainer x1.5 applies to a boss's foes whatever the ledger's battle kind."""
    eng, _ = _seaglass_catch(env, 0)
    eng._profile["mechanics"]["gen"] = 6
    eng.cap = lambda badges, owned=None: 33
    m = mon(1, 1, level=20, nick="Low")
    m.exp, m.held_item, m.ot_id, m.friendship = 20 ** 3, 0, 7, 70
    s, foes = st(party=[m]), [mon(9, 30, level=20)]
    s.player_id = 7
    eng.ledger.battle_kind = None
    before = eng.boss_exp(s, foes, double=False)["members"][0]["gain_up_to"]
    eng.ledger.battle_kind = "wild"
    assert eng.boss_exp(s, foes, double=False)["members"][0]["gain_up_to"] == before
    assert eng._exp_up_to(m, foes[0], s, 33, {}) < before       # the wild bound has no x1.5


def test_boss_exp_never_sums_part_of_the_team(env):
    eng, _ = _seaglass_catch(env, 0)
    eng.cap = lambda badges, owned=None: 33
    eng._exp_up_to = lambda m, f, state, cap, bag, trainer=False: 900 if f.species == 30 else None
    m = mon(1, 1, level=33, nick="At")
    m.exp = 34 ** 3 - 10_000
    r = eng.boss_exp(st(party=[m]), [mon(9, 30, level=33), mon(10, 2, level=33)], double=False)
    assert r["members"] == [{"name": "At", "level": 33, "cap": 33, "exp_to_next": None, "gain_up_to": None,
                             "passes_cap": None}]
    assert "not fully known" in r["note"] and "takes no one past" not in r["note"]


def test_boss_exp_with_unread_exp_takes_it_at_the_top_of_its_level(env):
    """Lv 30 (medium_fast), exp unread, 10000 from the team: from 31**3 - 1 that is past Lv 33."""
    eng, _ = _seaglass_catch(env, 0)
    eng.cap = lambda badges, owned=None: 33
    eng._exp_up_to = lambda m, f, state, cap, bag, trainer=False: 5000
    m = mon(1, 1, level=30, nick="Far")
    m.exp = None
    r = eng.boss_exp(st(party=[m]), [mon(9, 30, level=33), mon(10, 30, level=33)], double=False)
    assert r["members"][0]["passes_cap"] is True and r["members"][0]["exp_to_next"] is None
    eng._exp_up_to = lambda m, f, state, cap, bag, trainer=False: 100
    assert eng.boss_exp(st(party=[m]), [mon(9, 30, level=33)], double=False)["members"][0]["passes_cap"] is False


@pytest.mark.parametrize("setting, ko, boss", [(None, 122, 182), (0, 0, 0), (1, 61, 91), (1.5, 92, 137), (2, 122, 182)])
def test_the_exp_bounds_follow_the_exp_setting_of_the_state(env, setting, ko, boss):
    """Heart & Soul's rules, Capped 10 exp short of Lv 16: the wild Lv 8 foe pays 54 * 8 // 7 = 61, a trainer's 91."""
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    eng._profile["mechanics"] = {"exp_gen": 4, "exp_cap": {"below_cap_boost": False, "setting_max": 2}}
    b.exp_setting = setting
    row = eng.boss_exp(b, b.enemy_party, double=False)["members"][0]
    assert (row["gain_up_to"], row["passes_cap"]) == (boss, boss > 0)
    note = eng.exp_cap_note(b, battlers=[1])
    assert (note["members"][0]["gain_up_to"] if note else 0) == ko
    if note:
        assert ("highest (x2)" in note["note"]) is (setting is None)


def test_a_double_battle_bounds_two_kos_in_one_turn(env):
    """30 exp to the next level, 24 per KO: one KO cannot pass the cap, a spread move's two KOs (48) can."""
    eng, b = _seaglass_catch(env, 16 ** 3 - 30)
    eng.ledger.battle_kind = "trainer"
    b.enemy_party = [mon(9, 30, level=8), mon(10, 30, level=8), mon(11, 30, level=3)]
    b.battle_format = "single"
    assert eng.exp_cap_note(b, battlers=[1]) is None           # singles: one KO, unchanged
    for fmt in ("double", None):                               # an unread format counts as a double
        b.battle_format = fmt
        row = eng.exp_cap_note(b, battlers=[1])["members"][0]
        assert row["gain_up_to"] == 48 and row["from"] == "Rattata and Rattata" and row["passes_cap"]


def test_a_trainer_battle_before_gen_7_bounds_with_the_x1_5(env):
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    eng._profile["mechanics"]["gen"] = 5
    wild = eng.exp_cap_note(b, battlers=[1])["members"][0]["gain_up_to"]
    eng.ledger.battle_kind = "trainer"
    assert eng.exp_cap_note(b, battlers=[1])["members"][0]["gain_up_to"] > wild


def test_a_dead_member_is_in_neither_the_note_nor_over_cap(env):
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    dead = mon(3, 1, level=16, hp=0, nick="Fallen")
    dead.exp = 16 ** 3
    b.party.append(dead)
    assert "Fallen" not in str(eng.exp_cap_note(b))
    r = eng.after("battle_turn", {}, {}, b, b, [], Sink())
    assert r["over_cap"] == [] and not any("Fallen" in w for w in r["warnings"] if "dead" not in w)
    eng.ledger.run_over = True                              # after run_end nothing is over the cap any more
    b.party[2] = mon(3, 1, level=16, nick="Big")
    assert eng.after("battle_turn", {}, {}, b, b, [], Sink())["over_cap"] == []


def test_no_cap_warning_far_from_the_cap(env):
    eng, s = _growth_engine(env), Sink()
    low = mon(1, 1, level=10, nick="Low")
    low.exp = 1000
    events = [{"type": "battle_end", "data": {"outcome": "caught"}}]
    assert eng.after("catch", {}, {}, st("battle", party=[low]), st(party=[low]), events, s)["warnings"] == []


def test_ledger_rebuild_matches_live(env):
    ext, run = env
    eng, s = make_engine(env), Sink()
    log = []

    def emit(type_, data, *, state, shot=False, milestone=None):
        eid = f"e{len(log) + 1:06d}"
        log.append({"id": eid, "type": type_, "data": data})
        return eid

    wild(eng, emit, species=1, pers=900)
    end(eng, emit, "caught")
    wild(eng, emit, species=10, map_=(0, 17))
    end(eng, emit, "won", map_=(0, 17))
    eng.after("battle_turn", {}, {}, st("battle", party=[mon(100, hp=20)]),
              st("battle", party=[mon(100, hp=0), mon(900, hp=20)]), [], emit)
    (run / "events.jsonl").write_text("\n".join(json.dumps(e) for e in log) + "\n")
    rebuilt = RulesEngine(run, eng.rules, ext).ledger
    live = eng.ledger
    for attr in ("areas_used", "families_caught", "dead", "nicknames", "run_over", "badges",
                 "open_encounter", "party_mons", "battle_kind"):
        assert getattr(rebuilt, attr) == getattr(live, attr), attr
    assert rebuilt.summary() == live.summary()


def test_ledger_from_events_direct():
    led = RunLedger.from_events([
        {"id": "e1", "type": "encounter", "data": {"area_key": "a", "uses_area": True, "verdict": "counts"}},
        {"id": "e2", "type": "encounter_end", "data": {"encounter": "e1", "outcome": "ran"}},
        {"id": "e3", "type": "death", "data": {"personality": 5}}], {}, {})
    assert led.areas_used == {"a": "e1"} and led.open_encounter is None and 5 in led.dead


def test_ledger_reads_events_with_line_separator_chars(env):
    """json.dumps(ensure_ascii=False) writes U+2028 / U+0085 raw; str.splitlines() would split the event in two."""
    from pipeline.run.events import EventLog
    ext, run = env
    EventLog(run / "events.jsonl").append("death", {"personality": 5, "reason": "a b\x85c"})
    assert 5 in RulesEngine(run, make_engine(env).rules, ext).ledger.dead


def test_find_encounter_rule_blocked(env):
    eng, s = make_engine(env), Sink()
    assert eng.check("find_encounter", {}, st()) is None          # nothing used yet
    wild(eng, s)
    end(eng, s, "won")
    msg = eng.check("find_encounter", {"method": "land"}, st())
    assert msg and msg.startswith("rule_blocked") and "Route 101" in msg
    assert eng.check("find_encounter", {"purpose": "grind"}, st()) is None
    assert eng.check("find_encounter", {}, st(map_=(0, 17))) is None   # another area is still open
    assert eng.check("heal_at_center", {}, st()) is None


def test_find_encounter_not_blocked_when_rule_off(env):
    eng, s = make_engine(env, encounters={"first_per_area": False}), Sink()
    wild(eng, s)
    end(eng, s, "won")
    assert eng.check("find_encounter", {}, st()) is None


def test_give_item_refused_for_a_dead_pokemon_take_item_allowed(env):
    eng, s = make_engine(env), Sink()
    eng.ledger.apply({"id": "e1", "type": "death", "data": {"personality": 100}})
    state = st(party=[mon(100, 1, 5, nick="Gone"), mon(101, 10, 5)])
    msg = eng.check("give_item", {"slot": 1, "item": "Potion"}, state)
    assert msg and msg.startswith("rule_blocked") and "Gone" in msg
    assert eng.check("give_item", {"slot": 2, "item": "Potion"}, state) is None
    assert eng.check("take_item", {"slot": 1}, state) is None      # the item comes back before the burial
    assert eng.check("party_order", {"slot_a": 1, "slot_b": 2}, state) is None


def test_use_item_rules_dead_banned_repel_and_rare_candy_cap(env):
    eng = make_engine(env, banned_items=["Revive"], encounters={"repel_manipulation": "forbidden"})
    eng.ledger.apply({"id": "e1", "type": "death", "data": {"personality": 100}})
    party = [mon(100, 1, 5, nick="Gone"), mon(101, 10, 14, nick="Near"), mon(102, 10, 5, hp=0, nick="Zero")]
    state = st(party=party)
    assert "dead" in eng.check("use_item", {"item": "Potion", "slot": 1}, state)
    assert "dead" in eng.check("use_item", {"item": "Potion", "slot": 3}, state)      # 0 HP == dead
    assert "banned" in eng.check("use_item", {"item": "Revive", "slot": 2}, state)
    assert "forbidden" in eng.check("use_repel", {}, state)
    assert eng.check("use_item", {"item": "Potion", "slot": 2}, state) is None
    capped = eng.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[mon(5, 1, 15)]))
    assert capped and "level cap 15" in capped
    assert eng.check("use_item", {"item": "Rare Candy", "slot": 1, "allow_over_cap": True}, st(party=[mon(5, 1, 15)])) is None
    assert make_engine(env).check("use_repel", {}, state) is None


def test_battle_item_rules_items_allowed_banned_and_dead_target(env):
    """battle_turn({"item": ..., "target": 0-5}) gets the field use_item's refusals; target is the 0-based party slot."""
    eng = make_engine(env, banned_items=["Revive"])
    eng.ledger.apply({"id": "e1", "type": "death", "data": {"personality": 100}})
    state = st("battle", party=[mon(101, 10, 5, nick="Lead"), mon(100, 1, 5, nick="Gone"), mon(102, 10, 5, hp=0)])
    turn = lambda **a: eng.check("battle_turn", {"action": a}, state)   # noqa: E731
    assert turn(item="Potion", target=0) is None and turn(item="X Attack") is None
    assert "Gone" in turn(item="Potion", target=1) and "dead" in turn(item="Potion", target=2)
    assert "banned" in turn(item="Revive", target=0)
    assert turn(move=0) is None
    off = make_engine(env, battle={"items_allowed": False})
    msg = off.check("battle_turn", {"action": {"item": "Potion", "target": 0}}, state)
    assert msg.startswith("rule_blocked") and "items_allowed" in msg
    assert off.check("battle_turn", {"action": {"move": 0}}, state) is None


def test_no_items_in_battle_still_allows_a_catch(env):
    """A ball is thrown by `catch`, not by a battle item order: battle.items_allowed: false leaves it alone."""
    eng, s = make_engine(env, battle={"items_allowed": False}), Sink()
    wild(eng, s)
    assert eng.check("catch", {"ball": "Poké Ball"}, st("battle")) is None
    assert "items_allowed" in eng.check("battle_turn", {"action": {"item": "Poké Ball"}}, st("battle"))


def test_heal_at_center_refused_while_a_dead_pokemon_is_in_the_party(env):
    """tides-04: the nurse revived a dead Wingull. Refused before any press until it is buried; revives stay refused."""
    eng, s = make_engine(env), Sink()
    eng.ledger.apply({"id": "e1", "type": "death", "data": {"personality": 100}})
    lead, gone = mon(101, 10, 5, nick="Lead"), mon(100, 1, 5, hp=14, nick="Spindrift")   # healed after it fell
    msg = eng.check("heal_at_center", {}, st(party=[lead, gone]))
    assert msg.startswith("rule_blocked") and "Spindrift" in msg and "bury" in msg
    assert "Zero" in eng.check("heal_at_center", {}, st(party=[lead, mon(102, 10, 5, hp=0, nick="Zero")]))
    assert eng.check("heal_at_center", {}, st(party=[lead])) is None                      # buried: the heal runs
    assert "dead" in eng.check("use_item", {"item": "Revive", "slot": 2}, st(party=[lead, gone]))
    assert "dead" in eng.check("battle_turn", {"action": {"item": "Max Revive", "target": 1}},
                               st("battle", party=[lead, gone]))
    r = eng.after("walk_to", {}, {}, st(party=[lead, gone]), st(party=[lead, gone]), [], s)
    assert any("Spindrift" in w and "14 HP" in w for w in r["warnings"]) and not any("Lead" in w for w in r["warnings"])


def test_death_cause_event_is_the_faint_id(env):
    eng, s = make_engine(env), Sink()
    party, dead = [mon(1, 1, hp=20), mon(2, 10, hp=20)], [mon(1, 1, hp=0), mon(2, 10, hp=20)]
    events = [{"id": "e000007", "type": "faint", "data": {"personality": 2}},
              {"id": "e000009", "type": "faint", "data": {"personality": 1}}]
    eng.after("battle_turn", {}, {}, st("battle", party=party, enemy=[mon(9, 30)]),
              st("battle", party=dead, enemy=[mon(9, 30)]), events, s)
    assert s.of("death")[0][1]["cause_event"] == "e000009"


def test_death_waits_in_battle_for_the_faint_event(env):
    """The call that saw HP 0 may end before the "fainted!" page: the death follows the faint, linked to it."""
    eng, s = make_engine(env), Sink()
    party, dead = [mon(1, 1, hp=20), mon(2, 10, hp=20)], [mon(1, 1, hp=0), mon(2, 10, hp=20)]
    battle = lambda p: st("battle", party=p, enemy=[mon(9, 30)])  # noqa: E731
    eng.after("battle_turn", {}, {}, battle(party), battle(dead), [], s)
    assert not s.of("death")
    eng.after("battle_turn", {}, {}, battle(dead), battle(dead),
              [{"id": "e000042", "type": "faint", "data": {"personality": 1}}], s)
    assert s.of("death")[0][1]["cause_event"] == "e000042" and len(s.of("death")) == 1
    eng.after("battle_turn", {}, {}, battle(dead), battle(dead), [], s)
    assert len(s.of("death")) == 1


def test_death_written_at_battle_end_without_a_faint_event(env):
    eng, s = make_engine(env), Sink()
    party, dead = [mon(1, 1, hp=20), mon(2, 10, hp=20)], [mon(1, 1, hp=0), mon(2, 10, hp=20)]
    eng.after("battle_turn", {}, {}, st("battle", party=party, enemy=[mon(9, 30)]),
              st("battle", party=dead, enemy=[mon(9, 30)]), [], s)
    eng.after("battle_turn", {}, {}, st("battle", party=dead), st("overworld", party=dead), [], s)
    d = s.of("death")
    assert len(d) == 1 and d[0][1]["cause_event"] is None


def test_deferred_death_is_written_when_the_party_is_wiped_or_the_battle_ends_in_the_call(env):
    for tail in ("whiteout", "whole_party", "battle_end_heal"):
        eng, s = make_engine(env), Sink()
        party = [mon(1, 1, hp=20), mon(2, 10, hp=20)]
        if tail == "whiteout":
            dead = [mon(1, 1, hp=0), mon(2, 10, hp=0)]
            ev, after = [], st("battle", party=dead)
        elif tail == "whole_party":
            ev, after = [], st("battle", party=[mon(1, 1, hp=0), mon(2, 10, hp=0)])
        else:                                   # the battle ended in this call and the party was healed at once
            ev = [{"id": "e1", "type": "battle_end", "data": {"outcome": "unknown"}}]
            after = st("overworld", party=[mon(1, 1, hp=0), mon(2, 10, hp=20)])
        eng.after("battle_turn", {}, {}, st("battle", party=party), after, ev, s)
        d = s.of("death")
        assert d and d[0][1]["cause_event"] is None and d[0][1]["unknown"] == ["cause_event"], tail


def test_death_of_a_mon_healed_in_the_call_that_closes_the_battle(env):
    eng, s = make_engine(env), Sink()
    ev = [{"id": "e1", "type": "battle_end", "data": {"outcome": "unknown"}}]
    eng.after("heal_at_center", {}, {}, st("battle", party=[mon(1, 1, hp=0), mon(2, 10, hp=20)]),
              st("overworld", party=[mon(1, 1, hp=20), mon(2, 10, hp=20)]), ev, s)
    assert [c[1]["personality"] for c in s.of("death")] == [1]


def test_false_badge_read_is_not_believed_until_a_second_read_agrees(env):
    """A stale save-block read can show every badge (0xFF bytes): no permanent badge event from one read."""
    eng, s = make_engine(env), Sink()
    eng.after("walk_to", {}, {}, st(party=PARTY, badges=0), st(party=PARTY, badges=8), [], s)
    assert not s.of("badge") and eng.ledger.badges == 0
    eng.after("walk_to", {}, {}, st(party=PARTY, badges=0), st(party=PARTY, badges=0), [], s)   # the next read is sane
    eng.after("walk_to", {}, {}, st(party=PARTY, badges=0), st(party=PARTY, badges=8), [], s)   # garbage again, not in a row
    assert not s.of("badge")


def test_real_badge_out_of_gym_order_is_accepted_one_read_later(env):
    eng, s = make_engine(env), Sink()
    gap = NS(**{**vars(st(party=PARTY)), "badges": [2]})              # a hack's second gym done first
    eng.after("interact", {}, {}, st(party=PARTY, badges=0), gap, [], s)
    assert not s.of("badge")
    eng.after("walk_to", {}, {}, gap, gap, [], s)                    # two reads agree: believed
    assert [d["badge"] for _, d, _, _ in s.of("badge")] == [1]


def test_split_slots_checks_use_the_method_of_the_call(env):
    """separate_fishing_surf: find_encounter / grind look up the slot of their own method, not `<area>:unknown`."""
    eng, s = make_engine(env, encounters={"separate_fishing_surf": True}), Sink()
    assert "rule_blocked" in eng.check("grind_battles", {}, st())                # land slot unused: grinding would waste it
    wild(eng, s, species=10, tool="find_encounter")                      # route-101 land used
    end(eng, s, "won")
    msg = eng.check("find_encounter", {"method": "land"}, st())
    assert msg and msg.startswith("rule_blocked")
    assert eng.check("grind_battles", {}, st()) is None                          # grind is land: its slot is used
    assert eng.check("find_encounter", {"method": "old_rod"}, st()) is None   # the rod slot is still open
    wild(eng, s, species=30, tool="find_encounter", args={"method": "old_rod"})
    end(eng, s, "won")
    assert "rule_blocked" in eng.check("find_encounter", {"method": "super_rod"}, st())


def test_checks_use_the_guarded_badge_count_not_an_unconfirmed_read(env):
    """While a badge rise waits for a second read, Rare Candy / unbench checks use the confirmed (ledger) count too."""
    eng, s = make_engine(env), Sink()
    eng.after("walk_to", {}, {}, st(party=PARTY, badges=0), st(party=PARTY, badges=8), [], s)     # unconfirmed 8
    assert eng.ledger.badges == 0
    capped = eng.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[mon(5, 1, 15)], badges=8))
    assert capped and "level cap 15" in capped


# -- encounters.count_from: first_balls (the default) -------------------------------------------
NO_BALLS = {"Items": [], "Poké Balls": [], "TM/HM": [], "Berries": [], "Key Items": []}
BALLS = {**NO_BALLS, "Poké Balls": [{"id": 4, "name": "Poké Ball", "qty": 5}]}


def test_wild_before_balls_not_counted_area_unused(env):
    eng, s = make_engine(env), Sink()
    eng.bag_reader = lambda: NO_BALLS
    r = wild(eng, s)                    # the scripted Birch-rescue battle
    enc = s.of("encounter")[0][1]
    assert enc["verdict"] == "not_counted" and not enc["uses_area"] and "Poké Balls" in enc["why"]
    assert r["verdict"] == "not_counted" and "route-101" not in eng.ledger.areas_used
    assert eng.check("catch", {}, st("battle")).startswith("rule_blocked: not_counted")
    end(eng, s, "won")
    assert eng.check("find_encounter", {}, st()) is None
    eng.bag_reader = lambda: BALLS
    wild(eng, s, species=30)            # first encounter after balls
    assert s.of("encounter")[1][1]["verdict"] == "counts" and "route-101" in eng.ledger.areas_used
    assert s.types().count("balls_received") == 1


def test_not_counted_before_dupes_clause(env):
    eng, s = make_engine(env), Sink()
    eng.ledger.apply({"id": "e1", "type": "gift", "data": {"species": 1, "family": 1, "personality": 100}})  # starter
    eng.bag_reader = lambda: NO_BALLS
    wild(eng, s, species=2)
    assert s.of("encounter")[0][1]["verdict"] == "not_counted"


def test_balls_used_up_still_count_and_survive_rebuild(env):
    eng, s = make_engine(env), Sink()
    eng.bag_reader = lambda: BALLS
    wild(eng, s)
    end(eng, s, "won")
    eng.bag_reader = lambda: NO_BALLS      # every ball thrown or sold since
    wild(eng, s, map_=(0, 17))
    assert s.of("encounter")[1][1]["verdict"] == "counts"
    events = [{"id": f"e{i + 1:06d}", "type": t, "data": d} for i, (t, d, _, _) in enumerate(s.calls)]
    led = RunLedger.from_events(events, eng.area_of, eng.families)
    assert led.balls_received and set(led.areas_used) == {"route-101", "route-102"}


def test_balls_unreadable_counts_with_unknown(env):
    eng, s = make_engine(env), Sink()
    eng.bag_reader = lambda: {**NO_BALLS, "Poké Balls": "not_discovered"}
    wild(eng, s)
    enc = s.of("encounter")[0][1]
    assert enc["verdict"] == "counts" and enc["uses_area"] and enc["unknown"] == ["balls"]

    def boom():
        raise RuntimeError("bridge")
    eng.bag_reader = boom
    wild(eng, s, map_=(0, 17))
    assert s.of("encounter")[1][1]["verdict"] == "counts"


def test_count_from_start_keeps_old_behaviour(env):
    eng, s = make_engine(env, encounters={"count_from": "start"}), Sink()
    eng.bag_reader = lambda: NO_BALLS
    wild(eng, s)
    enc = s.of("encounter")[0][1]
    assert enc["verdict"] == "counts" and "unknown" not in enc


@pytest.mark.parametrize("tool,surfing,method", [
    ("walk_to", False, "land"), ("travel_to", False, "land"), ("heal_at_center", False, "land"),
    ("buy", False, "land"), ("pc_deposit", False, "land"), ("grind", False, "land"),
    ("walk_to", True, "water"), ("step", False, "land"), ("step", True, "water"),
    ("walk_to", None, "unknown"),                       # the surf bit cannot be read
    ("press_buttons", False, "unknown"),                # raw keys may start a script, not a step
    ("interact", True, "static"),
])
def test_walk_started_battle_method_from_the_surf_bit(env, tool, surfing, method):
    eng, s = make_engine(env), Sink()
    eng.surf_reader = lambda: surfing
    wild(eng, s, tool=tool)
    assert s.of("encounter")[0][1]["method"] == method


def test_walk_started_battle_unknown_without_a_surf_reader_or_when_it_throws(env):
    eng, s = make_engine(env), Sink()
    wild(eng, s)
    assert s.of("encounter")[0][1]["method"] == "unknown"
    end(eng, s, "won")
    eng.surf_reader = lambda: 1 / 0
    wild(eng, s, map_=(0, 17))
    assert s.of("encounter")[1][1]["method"] == "unknown"


def test_a_walk_started_method_from_an_unconfirmed_surf_bit_is_marked(env):
    eng, s = make_engine(env), Sink()
    path = eng.extracted_dir.parent / "profile.json"
    path.write_text(json.dumps({"layouts": {"PlayerAvatar": {"surf_bit_confirmed": False}}}))
    eng._profile = json.loads(path.read_text())
    eng.surf_reader = lambda: False
    wild(eng, s)
    enc = s.of("encounter")[0][1]
    assert enc["method"] == "land" and enc["surf_bit_unconfirmed"] is True
    end(eng, s, "won")
    path.write_text(json.dumps({"layouts": {"PlayerAvatar": {"surf_bit_confirmed": True}}}))   # confirmed by a Surf
    wild(eng, s, map_=(0, 17))
    assert "surf_bit_unconfirmed" not in s.of("encounter")[1][1]
    end(eng, s, "won")
    wild(eng, s, tool="find_encounter", args={"method": "land"}, map_=(0, 18))
    assert "surf_bit_unconfirmed" not in s.of("encounter")[2][1]


def test_an_unconfirmed_surf_method_is_keyed_unknown_when_surfing_counts_apart(env):
    """Review of a8d0437: a surfed battle logged as land must not leave the water slot open (a second encounter)."""
    eng, s = make_engine(env, encounters={"separate_fishing_surf": True}), Sink()
    path = eng.extracted_dir.parent / "profile.json"
    path.write_text(json.dumps({"layouts": {"PlayerAvatar": {"surf_bit_confirmed": False}}}))
    eng._profile = json.loads(path.read_text())
    eng.surf_reader = lambda: False
    wild(eng, s)
    enc = s.of("encounter")[0][1]
    assert (enc["method"], enc["method_read"], enc["surf_bit_unconfirmed"]) == ("unknown", "land", True)
    assert enc["area_key"].endswith(":unknown")
    end(eng, s, "won")
    eng.surf_reader = lambda: True
    wild(eng, s)                                        # the same area again, read as water: the area is spent
    assert s.of("encounter")[1][1]["uses_area"] is False


def test_an_unconfirmed_surf_method_keeps_its_value_when_surfing_does_not_count_apart(env):
    eng, s = make_engine(env), Sink()
    path = eng.extracted_dir.parent / "profile.json"
    path.write_text(json.dumps({"layouts": {"PlayerAvatar": {"surf_bit_confirmed": False}}}))
    eng._profile = json.loads(path.read_text())
    eng.surf_reader = lambda: False
    wild(eng, s)
    enc = s.of("encounter")[0][1]
    assert enc["method"] == "land" and "method_read" not in enc


def test_tool_stated_methods_ignore_the_surf_bit(env):
    eng, s = make_engine(env), Sink()
    eng.surf_reader = lambda: True
    wild(eng, s, tool="find_encounter", args={"method": "land"})
    assert s.of("encounter")[0][1]["method"] == "land"
    end(eng, s, "won")
    wild(eng, s, tool="fish", args={"rod": "old_rod"}, map_=(0, 17))
    assert s.of("encounter")[1][1]["method"] == "rod"

# -- the area's one encounter at stake: warn before walking, note it in battle ---------------------------
def _hurt(pers, hp):
    return NS(personality=pers, species=10, level=5, hp=hp, max_hp=20, nickname="", shiny=False, is_egg=False)


def test_find_encounter_at_risk_reasons_then_confirm(env):
    eng = make_engine(env)
    eng.bag_reader = lambda: BALLS
    eng.pc_reader = lambda: _pc(mon(3, 30))        # a living Pokémon left in the PC
    healthy = [mon(1, 10), mon(2, 30)]
    assert eng.check("find_encounter", {}, st(party=healthy)) is None
    cases = {"below half HP": [_hurt(1, 9), mon(2, 30)], "only one living": [mon(1, 10), _hurt(2, 0)]}
    for why, party in cases.items():
        msg = eng.check("find_encounter", {"method": "land"}, st(party=party))
        assert msg.startswith("encounter_at_risk") and why in msg and "Route 101" in msg and "confirm=True" in msg
        assert eng.check("find_encounter", {"confirm": True}, st(party=party)) is None
        assert "still unused" in eng.check("find_encounter", {"purpose": "grind"}, st(party=party))   # audit A7
    eng.ledger.apply({"id": "e1", "type": "balls_received", "data": {}})
    eng.bag_reader = lambda: NO_BALLS          # every ball thrown since
    msg = eng.check("find_encounter", {}, st(party=healthy))
    assert msg.startswith("encounter_at_risk") and "no Poké Balls" in msg


def test_walk_through_unused_grass_gets_find_encounters_warning(env):
    """tides-04 e000320: a heal walk crossed Route 101's unused grass with the lead at 10/26 HP, unwarned."""
    eng = make_engine(env)
    eng.bag_reader = lambda: BALLS
    hurt = st(party=[_hurt(1, 9), mon(2, 30)])
    msg = eng.walk_encounter(hurt)
    assert msg.startswith("encounter_at_risk") and "below half HP" in msg and "Route 101" in msg
    assert "confirm=True" in msg and "Stopped before the encounter tiles" in msg and "Nothing was pressed" not in msg
    for state, confirm in ((hurt, True), (st(party=[mon(1, 10), mon(2, 30)]), False)):
        note = eng.walk_encounter(state, confirm)
        assert note.startswith("Route 101's encounter is still unused") and "will count" in note
    eng.bag_reader = lambda: NO_BALLS                  # before the first Poké Balls: nothing counts, nothing said
    assert eng.walk_encounter(hurt) is None
    eng.bag_reader = lambda: BALLS
    s = Sink()
    wild(eng, s)
    end(eng, s, "won")                                 # the area is used: walking on is not a question
    assert "route-101" in eng.ledger.areas_used and eng.walk_encounter(hurt) is None


def _pc(*mons, graveyard=()):
    return {"boxes": [{"index": 0, "name": "BOX1", "mons": [{"slot": i, "mon": m} for i, m in enumerate(mons)]},
                      {"index": 1, "name": "GRAVEYARD", "mons": [{"slot": i, "mon": m} for i, m in enumerate(graveyard)]}]}


def test_find_encounter_one_living_warns_only_when_another_could_come(env):
    """tides-03 e000266: the starter is the run's only Pokémon: travelling alone is no choice, so no warning."""
    eng = make_engine(env)
    eng.bag_reader = lambda: BALLS
    alone = st(party=[mon(1, 10)])
    for pc in (None, lambda: _pc(), lambda: _pc(graveyard=[mon(9, 30)]), lambda: _pc(mon(3, 30, hp=0))):
        eng.pc_reader = pc                         # unread PC, empty, only the buried, only a fainted one
        assert eng.check("find_encounter", {}, alone) is None
    eng.pc_reader = lambda: _pc(mon(3, 30))        # a living one in the PC: travelling alone is a choice
    assert "only one living" in eng.check("find_encounter", {}, alone)
    eng.pc_reader = None                           # the PC unread, but the ledger owns a living one outside the party
    eng.ledger.apply({"id": "e1", "type": "gift", "data": {"personality": 3, "species": 30, "family": 30}})
    assert "only one living" in eng.check("find_encounter", {}, alone)
    eng.ledger.apply({"id": "e2", "type": "death", "data": {"personality": 3, "species": 30}})
    assert eng.check("find_encounter", {}, alone) is None
    msg = eng.check("find_encounter", {}, st(party=[_hurt(1, 9)]))    # other reasons stand alone
    assert "below half HP" in msg and "only one living" not in msg


def test_find_encounter_no_warning_before_first_balls_or_on_used_area(env):
    eng, s = make_engine(env), Sink()
    eng.bag_reader = lambda: NO_BALLS          # never owned a ball: the encounter does not count, nothing is at stake
    assert eng.check("find_encounter", {}, st(party=[mon(1, 10)])) is None
    eng.bag_reader = lambda: BALLS
    wild(eng, s)
    end(eng, s, "won")
    assert eng.check("find_encounter", {}, st(party=[mon(1, 10)])).startswith("rule_blocked")   # used: no at-risk


def test_counting_battle_notes_the_one_chance_and_run_spends_it(env):
    eng, s = make_engine(env), Sink()
    r = wild(eng, s)
    assert r["verdict"] == "counts" and "Route 101's one encounter" in r["note"] and "catching is allowed" in r["note"]
    r = end(eng, s, "ran")
    assert "Route 101" in r["note"] and "spent" in r["note"]
    eng2, s2 = make_engine(env), Sink()
    eng2.ledger.apply({"id": "e1", "type": "gift", "data": {"species": 10, "family": 10, "personality": 1}})
    assert "note" not in wild(eng2, s2, species=10)     # a dupe: the area is not at stake
    assert "note" not in end(eng2, s2, "ran")


def _whiteout_call(env, whiteout, faint_of):
    """tides-03 e000498..e000505: the last faint, the battle lost, and the game's revived party read after the warp."""
    eng, s = make_engine(env, whiteout=whiteout), Sink()
    for p in (1, 3, 4):     # fainted and died earlier in the battle
        eng.ledger.apply({"id": f"d{p}", "type": "death", "data": {"personality": p}})
    before = st("battle", party=[mon(1, hp=0), mon(2, 10, hp=3), mon(3, 30, hp=0), mon(4, 2, hp=0)], enemy=[mon(9, 30)])
    after = st("overworld", party=[mon(1), mon(2, 10), mon(3, 30), mon(4, 2)])   # healed at the Center
    ev = [{"id": f"e{p}", "type": "faint", "data": {"personality": p, "target": {"species_id": 10}}} for p in faint_of]
    eng.after("battle_turn", {}, {}, before, after, ev + [{"id": "e9", "type": "battle_end", "data": {"outcome": "lost"}}], s)
    return eng, s, after


def test_last_faint_before_a_whiteout_is_a_death_though_the_party_is_revived(env, tmp_path):
    from pipeline.nuzlocke.lookups import team_block
    from pipeline.run.check_log import check_log
    eng, s, after = _whiteout_call(env, "run_ends", [2])
    assert s.types() == ["death", "whiteout", "run_end"]
    assert s.of("death")[0][1]["personality"] == 2 and s.of("death")[0][1]["cause_event"] == "e2"
    for m in after.party:
        m.status = 0
    assert all(m["dead"] for m in team_block(NS(species={}), after, eng.ledger))     # state.json's team
    from pipeline.nuzlocke.engine import PLAY_TOOLS
    assert all(eng.check(t, {}, after).startswith("run_over") for t in PLAY_TOOLS)
    assert eng.check("team", {}, after) is None and eng.check("get_state", {}, after) is None
    # check-log on that record: the revived party in state.json is the dead party, not members missing from the cast
    run = tmp_path / "log"
    run.mkdir()
    named = ((1, 1, "Tide"), (2, 10, "Knot"), (3, 30, "Gull"), (4, 2, "Kelp"))
    log = [{"id": f"g{p}", "type": "gift", "data": {"personality": p, "species": sp, "nickname": n}} for p, sp, n in named]
    log += [{"id": f"x{p}", "type": "death", "data": {"personality": p, "species": sp}} for p, sp, _ in named if p != 2]
    log += [{"id": "e2", "type": "faint", "data": {"personality": 2, "target": {"species_id": 10}}}]
    log += [{"id": f"y{i}", "type": c[0], "data": c[1]} for i, c in enumerate(s.calls)]
    (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    (run / "state.json").write_text(json.dumps({"party": [{"species": sp, "nickname": n, "hp": 20} for _, sp, n in named]}))
    assert [g for g in check_log(run) if g["kind"] in ("faint_without_death", "cast_out_of_step")] == []


def test_lost_battle_kills_the_party_under_run_ends_and_only_the_fainted_under_penalty(env):
    _, s, _ = _whiteout_call(env, "run_ends", [])      # the last faint's text was missed: the loss still kills it
    assert [c[1]["personality"] for c in s.of("death")] == [2] and s.types()[-2:] == ["whiteout", "run_end"]
    _, s, _ = _whiteout_call(env, "continue_with_penalty", [])
    assert not s.of("death")
    _, s, _ = _whiteout_call(env, "continue_with_penalty", [2])
    assert [c[1]["personality"] for c in s.of("death")] == [2]


# Exp. Candies under the level cap ---------------------------------------------------------------
CANDY_TABLE = [100, 800, 3000, 10000, 30000]       # Seaglass's sExpCandyExperienceTable, read from its ROM


def _exp_candy_engine(env, growth=True, table=CANDY_TABLE, **rules):
    from tests.test_grind import ITEMS
    ext, _ = env
    (ext / "items.json").write_text(json.dumps({str(k): v for k, v in ITEMS.items()}))
    if table is not None:
        (ext.parent / "profile.json").write_text(json.dumps({"mechanics": {"exp_candy": {"values": table}}}))
    sp = _species()
    if growth:
        sp["1"]["growth_rate"] = "medium_fast"
    (ext / "species.json").write_text(json.dumps(sp))
    return make_engine(env, **rules)


def test_exp_candy_over_the_cap_is_refused_with_what_still_fits(env):
    eng = _exp_candy_engine(env)                       # cap 15 at 0 badges: 4095 exp at most (medium fast)
    m = mon(5, 1, 14)
    m.exp = 3000                                       # 1095 to spare: an M (3000) passes, one S or ten XS fit
    out = eng.check("use_item", {"item": "Exp. Candy M", "slot": 1}, st(party=[m]))
    assert out.startswith("rule_blocked") and "1095 exp to spare" in out
    assert "still fits: 10 Exp. Candy XS or 1 Exp. Candy S" in out
    assert eng.check("use_item", {"item": "Exp. Candy S", "slot": 1}, st(party=[m])) is None
    m.exp = 4095 - 100                                 # an XS reaches exactly the last exp of the cap level
    assert eng.check("use_item", {"item": "Exp. Candy XS", "slot": 1}, st(party=[m])) is None
    m.exp = 4095
    assert "no Exp. Candy fits" in eng.check("use_item", {"item": "exp. candy xs", "slot": 1}, st(party=[m]))
    assert eng.check("use_item", {"item": "Exp. Candy XL", "slot": 1, "allow_over_cap": True}, st(party=[m])) is None
    assert eng.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[mon(5, 1, 14)])) is None   # unchanged


def test_exp_candy_is_not_checked_when_caps_are_off(env):
    eng = _exp_candy_engine(env, level_cap={"enabled": False})
    m = mon(5, 1, 14)
    m.exp = 4095
    assert eng.check("use_item", {"item": "Exp. Candy XL", "slot": 1}, st(party=[m])) is None


def test_exp_candy_without_growth_data_or_cap_fails_closed(env):
    m = mon(5, 1, 14)
    m.exp = 3000
    out = _exp_candy_engine(env, growth=False).check("use_item", {"item": "Exp. Candy XS", "slot": 1}, st(party=[m]))
    assert out.startswith("cap_unknown")
    unread = st(party=[m])
    unread.badges = None
    eng, s = _exp_candy_engine(env), Sink()
    assert eng.check("use_item", {"item": "Exp. Candy XS", "slot": 1}, unread).startswith("cap_unknown")
    args = {"item": "Exp. Candy XS", "slot": 1, "allow_over_cap": True}
    eng.after("use_item", args, {"status": "done"}, unread, unread, [], s)
    assert [c for c in s.of("rule_note") if c[1]["note"] == "over_cap"][0][1]["unknown"] == ["cap"]



def test_exp_candy_without_the_rom_table_is_refused_under_a_cap(env):
    eng = _exp_candy_engine(env, table=None)
    m = mon(5, 1, 14)
    m.exp = 0
    out = eng.check("use_item", {"item": "Exp. Candy XS", "slot": 1}, st(party=[m]))
    assert out.startswith("cap_unknown") and "candy exp table is not known" in out
    assert eng.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[m])) is None
    assert eng.check("use_item", {"item": "Exp. Candy XS", "slot": 1, "allow_over_cap": True}, st(party=[m])) is None
    s = Sink()      # fix wave round 5, item 8: used anyway under the cap, it is logged as the refusal promised
    eng.after("use_item", {"item": "Exp. Candy XS", "slot": 1, "allow_over_cap": True}, {"status": "done"},
              st(party=[m]), st(party=[m]), [], s)
    (note,) = [c[1] for c in s.of("rule_note") if c[1]["note"] == "over_cap"]
    assert note["unknown"] == ["candy_exp"] and note["over_cap"] == [] and note["cap"] == 15
    assert _exp_candy_engine(env, table=None, level_cap={"enabled": False}).check(
        "use_item", {"item": "Exp. Candy XL", "slot": 1}, st(party=[m])) is None


def test_candies_take_their_exp_from_the_table():
    from pipeline.nuzlocke.candies import candies
    from tests.test_grind import ITEMS
    rare, exp = candies(ITEMS.values(), CANDY_TABLE)
    assert rare["name"] == "Rare Candy" and [(r["name"], n) for r, n in exp][:2] == [("Exp. Candy XS", 100), ("Exp. Candy S", 800)]
    assert [n for _, n in candies(ITEMS.values(), [1, 2, 3, 4, 5])[1]] == [1, 2, 3, 4, 5]
    assert [n for _, n in candies(ITEMS.values(), None)[1]] == [None] * 5

def _revived(eng, pers=100, nick="Spindrift"):
    """A Pokémon dead by the ledger that a scripted heal brought back to full HP."""
    eng.ledger.apply({"id": "e1", "type": "death", "data": {"personality": pers}})
    return mon(pers, 1, 5, hp=20, nick=nick)


def test_party_order_never_puts_a_dead_pokemon_in_the_lead(env):
    eng = make_engine(env)
    gone, a, b = _revived(eng), mon(101, 10, nick="Lead"), mon(102, 30, nick="Gull")
    for args in ({"slot_a": 1, "slot_b": 2}, {"slot_a": 2, "slot_b": 1}):
        msg = eng.check("party_order", args, st(party=[a, gone, b]))
        assert msg.startswith("rule_blocked") and "Spindrift" in msg and "bury" in msg
    assert eng.check("party_order", {"slot_a": 1, "slot_b": 3}, st(party=[gone, a, b])) is None   # out of the lead
    assert eng.check("party_order", {"slot_a": 2, "slot_b": 3}, st(party=[a, gone, b])) is None   # behind the lead


def test_battle_switch_to_a_dead_pokemon_is_refused_by_its_menu_slot(env):
    """The switch slot indexes gPlayerParty as read now (battle order after a switch), not the order before it."""
    eng = make_engine(env)
    gone, a, b = _revived(eng), mon(101, 10, nick="Lead"), mon(102, 30, nick="Gull")
    battle = st("battle", party=[b, a, gone])       # Gull switched in: the order was Lead, Spindrift, Gull
    msg = eng.check("battle_turn", {"action": {"switch": 2}}, battle)
    assert msg.startswith("rule_blocked") and "Spindrift" in msg
    assert eng.check("battle_turn", {"action": {"switch": 1}}, battle) is None   # Lead: menu slot 1, party slot 0 before
    assert eng.check("battle_turn", {"action": {"switch": 0}}, st("battle", party=[a, gone, b])) is None
    assert eng.check("battle_turn", {"action": {"switch": 1}}, None).startswith("rule_check_failed")


def test_a_dead_lead_is_an_encounter_risk_and_find_encounter_refuses(env):
    eng = make_engine(env)
    eng.bag_reader = lambda: BALLS
    gone, a = _revived(eng), mon(101, 10, nick="Lead")
    lead_dead = st(party=[gone, a])
    assert any("Spindrift" in w and "bury" in w for w in eng._encounter_risk(lead_dead))
    for args in ({}, {"confirm": True}, {"purpose": "grind"}):
        msg = eng.check("find_encounter", args, lead_dead)
        assert msg.startswith("rule_blocked") and "Spindrift" in msg and "bury" in msg
    assert eng.check("fish", {"rod": "Old Rod"}, lead_dead).startswith("rule_blocked")
    walk = eng.walk_encounter(lead_dead)
    assert walk.startswith("encounter_at_risk") and "Spindrift" in walk and "bury" in walk
    assert eng.check("find_encounter", {}, st(party=[a, gone])) is None          # dead but not the lead


def _egg(pers=900):
    return NS(personality=pers, species=10, level=1, hp=15, max_hp=15, nickname="EGG", shiny=False, is_egg=True)


def test_an_egg_in_slot_1_is_never_the_lead(env):
    """Audit A11: the game skips an Egg when it sends out its first Pokémon; so do the lead checks."""
    eng = make_engine(env)
    eng.bag_reader = lambda: BALLS
    eng.pc_reader = lambda: _pc(mon(3, 30))        # a living one in the PC
    behind_egg = st(party=[_egg(), _revived(eng)])
    msg = eng.check("find_encounter", {}, behind_egg)
    assert msg.startswith("rule_blocked") and "Spindrift" in msg and "bury" in msg
    walk = eng.walk_encounter(behind_egg)
    assert walk.startswith("encounter_at_risk") and "Spindrift" in walk
    low = NS(personality=101, species=10, level=5, hp=1, max_hp=30, nickname="Tide", shiny=False, is_egg=False)
    for warn in (eng.check("find_encounter", {}, st(party=[_egg(), low, mon(102, 30)])),
                 eng.walk_encounter(st(party=[_egg(), low, mon(102, 30)]))):
        assert warn.startswith("encounter_at_risk") and "Tide is below half HP" in warn.replace("lead ", "")
    msg = eng.check("find_encounter", {}, st(party=[_egg(), mon(102, 30)]))        # an Egg is not a living Pokémon
    assert msg.startswith("encounter_at_risk") and "only one living" in msg and "below half" not in msg
    gone, a = _revived(eng), mon(101, 10, nick="Lead")
    for party, swap in (([_egg(), a, gone], (2, 3)), ([a, gone, _egg()], (1, 3))):   # the swap leaves the dead one first
        msg = eng.check("party_order", {"slot_a": swap[0], "slot_b": swap[1]}, st(party=party))
        assert msg.startswith("rule_blocked") and "Spindrift" in msg
    assert eng.check("party_order", {"slot_a": 1, "slot_b": 2}, st(party=[_egg(), a, gone])) is None


# -- double and partner battles: battle_turn({"orders": [...]}), partner slots, choose_party ---------------------
def _orders_state(fmt="double"):
    """Party (0-based): 0 Lead, 1 Gone (dead by the rules, healed to 20 HP), 2 Mate, 3-5 not owned (a partner's)."""
    s = st("battle", party=[mon(101, 10, nick="Lead"), mon(100, 1, nick="Gone"), mon(102, 10, nick="Mate"),
                            mon(300, 30, nick="Pal"), mon(301, 30), mon(302, 30)])
    s.battle_format = fmt
    return s


def _orders_engine(env, **rules):
    eng = make_engine(env, **rules)
    for p in (101, 100, 102):
        eng.ledger.apply({"id": f"g{p}", "type": "gift", "data": {"personality": p, "species": 10}})
    eng.ledger.apply({"id": "e1", "type": "death", "data": {"personality": 100}})
    return eng


def orders(eng, state, *o):
    return eng.check("battle_turn", {"action": {"orders": list(o)}}, state)


def test_orders_dead_switch_refused(env):
    eng, s = _orders_engine(env), _orders_state()
    msg = orders(eng, s, {"pos": "left", "move": 0, "target": "foe_left"}, {"pos": "right", "switch": 1})
    assert msg.startswith("rule_blocked") and "Gone" in msg and msg.endswith(" (order for right)")
    assert orders(eng, s, {"pos": "left", "move": 0}, {"pos": "right", "switch": 2}) is None


def test_orders_banned_item_refused(env):
    eng, s = _orders_engine(env, banned_items=["Revive"]), _orders_state()
    msg = orders(eng, s, {"pos": "left", "item": "Revive", "target": 2}, {"pos": "right", "move": 1})
    assert msg.startswith("rule_blocked") and "banned" in msg and msg.endswith(" (order for left)")
    assert orders(eng, s, {"pos": "left", "item": "Potion", "target": 2}, {"pos": "right", "move": 1}) is None
    off = _orders_engine(env, battle={"items_allowed": False})
    assert "items_allowed" in orders(off, s, {"pos": "right", "item": "Potion", "target": 0})


def test_orders_item_on_dead_target_refused(env):
    eng, s = _orders_engine(env), _orders_state()
    msg = orders(eng, s, {"pos": "left", "move": 0}, {"pos": "right", "item": "Max Revive", "target": 1})
    assert msg.startswith("rule_blocked") and "dead" in msg and msg.endswith(" (order for right)")


def test_orders_unread_party_fails_closed(env):
    eng = _orders_engine(env)
    assert orders(eng, None, {"pos": "left", "switch": 2}).startswith("rule_check_failed")
    broken = _orders_state()
    broken.party[2] = {"raw": "bad checksum"}
    assert orders(eng, broken, {"pos": "left", "move": 0}, {"pos": "right", "switch": 2}).startswith("rule_check_failed")
    assert orders(eng, broken, {"pos": "left", "item": "Potion", "target": 2}).startswith("rule_check_failed")


def test_partner_slot_refused_in_partner_battle(env):
    eng, s = _orders_engine(env), _orders_state("partner")
    msg = orders(eng, s, {"pos": "left", "switch": 3})
    assert msg.startswith("rule_blocked") and "partner" in msg and msg.endswith(" (order for left)")
    assert orders(eng, s, {"pos": "left", "item": "Potion", "target": 4}).startswith("rule_blocked")
    # the singles form (a forced replacement in a partner battle) is refused the same way
    assert eng.check("battle_turn", {"action": {"switch": 5}}, s).startswith("rule_blocked")
    assert eng.check("battle_turn", {"action": {"item": "Potion", "target": 3}}, s).startswith("rule_blocked")
    assert eng.check("battle_turn", {"action": {"switch": 2}}, s) is None
    eng.ledger.apply({"id": "c1", "type": "catch", "data": {"personality": 300, "species": 30}})
    assert orders(eng, s, {"pos": "left", "switch": 3}) is None      # one of ours that sits in slot 3


def test_partner_slot_allowed_in_double(env):
    eng, s = _orders_engine(env), _orders_state("double")
    assert orders(eng, s, {"pos": "left", "switch": 3}, {"pos": "right", "item": "Potion", "target": 4}) is None
    assert eng.check("battle_turn", {"action": {"switch": 5}}, s) is None


def test_choose_party_dead_slot_refused(env):
    eng, s = _orders_engine(env), _orders_state(None)
    msg = eng.check("choose_party", {"slots": [1, 2, 3]}, s)        # 1-based: slot 2 is Gone
    assert msg.startswith("rule_blocked") and "Gone" in msg and "cannot fight" in msg
    assert eng.check("choose_party", {"slots": [3, 1, 4]}, s) is None
    assert eng.check("choose_party", {"slots": [1, 3, 4]}, None).startswith("rule_check_failed")


def test_singles_switch_check_unchanged(env):
    """A single battle (or a state with no battle_format): the singles switch and item checks are as before."""
    eng = _orders_engine(env)
    for fmt in ("single", None):
        s = _orders_state(fmt)
        msg = eng.check("battle_turn", {"action": {"switch": 1}}, s)
        assert msg.startswith("rule_blocked") and "Gone" in msg and "(order for" not in msg
        assert eng.check("battle_turn", {"action": {"switch": 3}}, s) is None
        assert eng.check("battle_turn", {"action": {"item": "Potion", "target": 4}}, s) is None
    plain = st("battle", party=[mon(101, 10), mon(300, 30), mon(301, 30), mon(302, 30)])   # no battle_format attribute
    assert eng.check("battle_turn", {"action": {"switch": 3}}, plain) is None


# -- partner battles: the partner's Pokémon are not ours (after) ---------------------------------------------------
OURS4 = (1, 2, 3, 4)       # owned: 1 Bulbasaur, 2-4 Pidgey; 1-3 fight (picked 2, 1, 3), 4 stays out
PARTNER = (7, 8, 9)        # the partner's three, written to slots 3-5 by the game


def _p(fmt, mode="battle", party=(), badges=0):
    s = st(mode, party=party, enemy=[mon(500, 30)] if mode == "battle" else None, badges=badges)
    s.battle_format = fmt
    return s


def _ours4(hp=None):
    hp = hp or {}
    return [mon(p, 1 if p == 1 else 10, hp=hp.get(p, 20)) for p in OURS4]


def _battle_party(hp=None, partner_hp=None, partner_level=5):
    """The battle arrangement: picked 2, 1, 3 in slots 0-2, the partner's in 3-5."""
    hp, partner_hp = hp or {}, partner_hp or {}
    ours = {m.personality: m for m in _ours4(hp)}
    return [ours[2], ours[1], ours[3]] + [mon(p, 30, partner_level, hp=partner_hp.get(p, 20)) for p in PARTNER]


def _partner_engine(env, **rules):
    eng, s = make_engine(env, **rules), Sink()
    eng.after("walk_to", {}, {}, st(party=_ours4()), st(party=_ours4()), [], s)     # all four owned (gifts)
    assert len(s.of("gift")) == 4
    start = {"id": "e9", "type": "battle_start", "data": {"kind": "trainer", "format": "partner", "opponent": [],
                                                           "party": []}}
    s = Sink()
    eng.after("interact", {}, {}, st(party=_ours4()), _p("partner", party=_battle_party()), [start], s)
    # the battle start: the partner's three are no gifts (2-4 are unusable gifts, the field unread: D-209's note)
    assert [c for c in s.calls if c[1].get("note") != "unusable_fielded"] == []
    return eng, Sink()


def _end(eng, s, before_party, after_party, outcome="won", fmt=None, faint=()):
    ev = [*faints(*faint), {"id": "e8", "type": "battle_end", "data": {"outcome": outcome}}]
    return eng.after("battle_turn", {}, {}, _p("partner", party=before_party), _p(fmt, "overworld", after_party), ev, s)


def test_partner_mons_no_gift_at_battle_start(env):
    eng, s = _partner_engine(env)
    eng.after("battle_turn", {}, {}, _p("partner", party=_battle_party()), _p("partner", party=_battle_party()), [], s)
    # the battle ended; the party is still in its battle arrangement for a moment (the format reads None)
    _end(eng, s, _battle_party(), _battle_party())
    eng.after("walk_to", {}, {}, _p(None, "overworld", _battle_party()), _p(None, "overworld", _battle_party()), [], s)
    assert not s.of("gift") and not s.of("death") and not s.of("whiteout")
    assert all(p not in eng.ledger.party_mons for p in PARTNER)


def test_partner_mon_faint_no_death(env):
    eng, s = _partner_engine(env)
    down = _battle_party(partner_hp={8: 0})
    pf = {"id": "e7", "type": "partner_faint", "data": {"personality": 8}}
    eng.after("battle_turn", {}, {}, _p("partner", party=_battle_party()), _p("partner", party=down), [pf], s)
    _end(eng, s, down, down)
    eng.after("walk_to", {}, {}, _p(None, "overworld", down), _p(None, "overworld", _ours4()), [], s)
    assert not s.of("death") and not s.of("whiteout") and not s.of("run_end")


def test_our_faint_in_partner_battle_is_death(env):
    eng, s = _partner_engine(env)
    down = _battle_party(hp={1: 0})
    eng.after("battle_turn", {}, {}, _p("partner", party=_battle_party()), _p("partner", party=down), faints(1), s)
    d = s.of("death")
    assert len(d) == 1 and d[0][1]["personality"] == 1
    _end(eng, s, down, down)
    eng.after("walk_to", {}, {}, _p(None, "overworld", down), _p(None, "overworld", _ours4({1: 0})), [], s)
    assert len(s.of("death")) == 1 and 1 in eng.ledger.dead and not s.of("whiteout")


def test_partner_win_all_ours_fainted_no_whiteout(env):
    eng, s = _partner_engine(env)
    hp0 = {1: 0, 2: 0, 3: 0}
    down = _battle_party(hp=hp0)
    eng.after("battle_turn", {}, {}, _p("partner", party=_battle_party()), _p("partner", party=down),
              faints(1, 2, 3), s)
    assert sorted(d[1]["personality"] for d in s.of("death")) == [1, 2, 3]
    assert not s.of("whiteout")                       # the partner fights on
    _end(eng, s, down, down)                          # the partner won it: a win (owner's ruling)
    assert not s.of("whiteout")
    eng.after("walk_to", {}, {}, _p(None, "overworld", down), _p(None, "overworld", down), [], s)
    assert not s.of("whiteout")                       # still the battle arrangement after the win
    eng.after("walk_to", {}, {}, _p(None, "overworld", down), _p(None, "overworld", _ours4(hp0)), [], s)
    assert not s.of("whiteout") and not s.of("run_end") and len(s.of("death")) == 3
    assert eng.check("walk_to", {}, st()) is None     # 4 lives: the run goes on


def test_partner_battle_lost_is_whiteout(env):
    eng, s = _partner_engine(env)
    down = _battle_party(hp={1: 0, 2: 0, 3: 0}, partner_hp={7: 0, 8: 0, 9: 0})
    _end(eng, s, down, _ours4({1: 0, 2: 0, 3: 0}), outcome="lost", faint=(1, 2, 3))
    assert s.of("whiteout") and s.of("run_end")
    assert sorted(d[1]["personality"] for d in s.of("death")) == [1, 2, 3, 4]   # run_ends: ours only, never the partner's


def test_restore_after_battle_no_gift_no_release(env):
    eng, s = _partner_engine(env)
    _end(eng, s, _battle_party(), _ours4())           # the restore inside the battle_end call
    eng.after("walk_to", {}, {}, _p(None, "overworld", _ours4()), _p(None, "overworld", _ours4()), [], s)
    assert s.types() == []
    eng2, s2 = _partner_engine(env)                   # the restore one call after the battle_end
    _end(eng2, s2, _battle_party(), _battle_party())
    eng2.after("walk_to", {}, {}, _p(None, "overworld", _battle_party()), _p(None, "overworld", _ours4()), [], s2)
    assert s2.types() == []


def test_level_cap_ignores_partner_mons(env):
    eng, s = _partner_engine(env)
    big = _battle_party(partner_level=50)             # the cap is 15
    r = eng.after("battle_turn", {}, {}, _p("partner", party=big), _p("partner", party=big), [], s)
    assert r["over_cap"] == [] and r["warnings"] == []
    r = _end(eng, s, big, big)
    assert r["over_cap"] == [] and not s.of("rule_note")


# -- the death's cause (item 84): from the faint's hit and the battle, never "the foe's first Pokémon" --------------
def _start(eng, s, kind="trainer", trainer="YOUNGSTER JOEY", enemy=None):
    enemy = enemy or [mon(9, 10), mon(8, 30)]
    party = [mon(1, 1, hp=20), mon(2, 10, hp=20)]
    eng.after("battle_turn", {}, {}, st(party=party), st("battle", party=party, enemy=enemy),
              [{"id": "e1", "type": "battle_start", "data": {"kind": kind, "trainer": trainer, "opponent": []}}], s)
    return party, enemy


def _faint(pers, **data):
    return {"id": "e000077", "type": "faint", "data": {"personality": pers, "turn": 3, "unknown": [], **data}}


def test_death_cause_names_the_trainers_second_pokemon_and_its_move(env):
    eng, s = make_engine(env), Sink()
    _, enemy = _start(eng, s)
    hit = {"side": "foe", "attacker": "Foe Rattata", "move": "Tackle", "target": "Leaf", "source": "move", "unknown": []}
    eng.after("battle_turn", {}, {}, st("battle", party=[mon(1, 1, hp=20), mon(2, 10)], enemy=enemy),
              st("battle", party=[mon(1, 1, hp=0), mon(2, 10)], enemy=enemy),
              [_faint(1, hit=hit, attacker={"personality": 8, "species": "Rattata", "species_id": 30},
                      battle_kind="trainer", trainer="YOUNGSTER JOEY")], s)
    c = s.of("death")[0][1]["cause"]
    assert c["opponent"] == 30 and c["move"] == "Tackle" and c["attacker"]["personality"] == 8
    assert c["battle"] == "trainer" and c["trainer"] == "YOUNGSTER JOEY" and c["unknown"] == []


def test_death_cause_in_a_double_battle_is_the_attacker_by_position(env):
    eng, s = make_engine(env), Sink()
    _, enemy = _start(eng, s, trainer="TWINS GINA & MIA", enemy=[mon(51, 273), mon(52, 270)])
    hit = {"side": "foe", "attacker": "Foe Lotad", "move": "Absorb", "source": "move", "unknown": [],
           "attacker_pos": "foe_right", "target_pos": "right"}
    eng.after("battle_turn", {}, {}, st("battle", party=[mon(1, 1), mon(2, 10, hp=20)], enemy=enemy),
              st("battle", party=[mon(1, 1), mon(2, 10, hp=0)], enemy=enemy),
              [_faint(2, hit=hit, pos="right", attacker={"personality": 52, "species": "Lotad", "species_id": 270,
                                                         "battler": 3, "seat": "foe"})], s)
    c = s.of("death")[0][1]["cause"]
    assert c["opponent"] == 270 and c["attacker"]["pos"] == "foe_right" and c["move"] == "Absorb"
    assert c["trainer"] == "TWINS GINA & MIA"        # from the battle_start: the faint did not say


def test_whiteout_death_with_no_hit_is_the_lost_battle(env):
    eng, s = make_engine(env), Sink()
    party, enemy = _start(eng, s)
    eng.after("battle_turn", {}, {}, st("battle", party=party, enemy=enemy), st(party=party),
              [{"id": "e2", "type": "battle_end", "data": {"outcome": "lost"}}], s)
    assert len(s.of("death")) == 2
    for _, d, *_ in s.of("death"):
        c = d["cause"]
        assert c["lost_battle"] is True and c["trainer"] == "YOUNGSTER JOEY" and "opponent" not in c
        assert "opponent" in c["unknown"] and "move" in c["unknown"]


def test_faint_with_no_hit_invents_no_opponent(env):
    eng, s = make_engine(env), Sink()
    party, enemy = _start(eng, s, kind="wild", trainer=None, enemy=[mon(9, 30)])
    hit = {"side": "unknown", "attacker": None, "move": None, "source": "other", "unknown": ["cause"]}
    eng.after("battle_turn", {}, {}, st("battle", party=party, enemy=enemy),
              st("battle", party=[mon(1, 1, hp=0), mon(2, 10)], enemy=enemy),
              [_faint(1, hit=hit, attacker=None, battle_kind="wild", trainer=None)], s)
    c = s.of("death")[0][1]["cause"]
    assert "opponent" not in c and "attacker" not in c and c["battle"] == "wild"
    assert set(c["unknown"]) == {"opponent", "move"}
    # its own move (a self marker on the faint, whatever its exact field): carried over, still no opponent
    eng2, s2 = make_engine(env), Sink()
    _start(eng2, s2, enemy=[mon(9, 30)])
    eng2.after("battle_turn", {}, {}, st("battle", party=party, enemy=enemy),
               st("battle", party=[mon(1, 1, hp=0), mon(2, 10)], enemy=enemy),
               [_faint(1, hit={**hit, "move": "Memento", "self": True}, attacker=None)], s2)
    c = s2.of("death")[0][1]["cause"]
    assert c["self"] is True and c["move"] == "Memento" and "opponent" not in c and c["unknown"] == []


def test_death_cause_of_a_confusion_self_hit_is_self_inflicted(env):
    """Confused, hurt itself, fainted: the hit's attacker is the Pokémon itself, never an ally or a foe."""
    eng, s = make_engine(env), Sink()
    party, enemy = _start(eng, s)
    hit = {"side": "you", "attacker": "Leaf", "move": None, "target": "Leaf", "source": "confusion", "unknown": []}
    eng.after("battle_turn", {}, {}, st("battle", party=party, enemy=enemy),
              st("battle", party=[mon(1, 1, hp=0), mon(2, 10)], enemy=enemy),
              [_faint(1, hit=hit, attacker={"personality": 1, "species": "Leaf", "species_id": 1})], s)
    c = s.of("death")[0][1]["cause"]
    assert c["self"] is True and c["self_kind"] == "confusion" and "attacker" not in c and "opponent" not in c
    assert c["unknown"] == []


def test_old_death_cause_shape_still_reads(env):
    from pipeline.run.cast import build_cast
    eng = make_engine(env)
    old = [{"id": "e1", "type": "gift", "data": {"species": 1, "personality": 7, "nickname": "Gull", "level": 2}},
           {"id": "e2", "type": "death", "data": {"personality": 7, "species": 1, "cause": {"opponent": 69},
                                                  "cause_event": None}}]
    led = RunLedger.from_events(old, None, eng.families, eng.shed)
    assert led.key(mon(7, 1)) in led.dead
    m = build_cast(old, {"pokemon": {}})["members"]["00000007"]
    assert m["status"] == "dead" and m["moments"][-1]["kind"] == "death"


def test_grind_and_fish_cannot_slip_past_the_unused_area_gate(env):
    """audit A7: purpose="grind" and fish skipped the used-area refusal and the encounter_at_risk stop."""
    eng = make_engine(env)
    eng.ledger.apply({"id": "e1", "type": "balls_received", "data": {}})
    eng.bag_reader = lambda: NO_BALLS
    hurt = st(party=[_hurt(1, 3), mon(2, 30)])                    # no balls, lead at 3/20, Route 101 unused
    assert eng.check("find_encounter", {"method": "land"}, hurt).startswith("encounter_at_risk")
    grind = eng.check("find_encounter", {"method": "land", "purpose": "grind"}, hurt)
    assert grind == eng.check("grind_battles", {}, hurt) and "still unused" in grind
    fish = eng.check("fish", {"rod": "old_rod"}, hurt)
    assert fish.startswith("encounter_at_risk") and "Route 101" in fish
    assert eng.check("fish", {"rod": "old_rod", "confirm": True}, hurt) is None
    eng.ledger.areas_used["route-101"] = "e000001"                # the area spent: grinding is what is left
    assert eng.check("find_encounter", {"method": "land", "purpose": "grind"}, hurt) is None
    used = eng.check("fish", {"rod": "old_rod", "confirm": True}, hurt)
    assert used.startswith("rule_blocked") and "already used" in used and "purpose=\"grind\"" in used


@pytest.mark.parametrize("surfing, method", [(False, "land"), (True, "water"), (None, "unknown")])
def test_honey_goes_through_find_encounters_check_and_logs_its_method(env, surfing, method):
    honey = {"name": "Honey", "field_use": 2, "description": "Sweet honey that\nattracts wild\nPokémon when used."}
    (env[0] / "items.json").write_text(json.dumps({"153": honey, "28": {"name": "Potion", "field_use": 1}}))
    eng, s = make_engine(env), Sink()
    eng.surf_reader = lambda: surfing
    eng.ledger.apply({"id": "e1", "type": "balls_received", "data": {}})
    eng.bag_reader = lambda: NO_BALLS
    hurt, use = st(party=[_hurt(1, 3), mon(2, 30)]), {"item": "Honey"}
    risk = eng.check("use_item", use, hurt)
    assert risk.startswith("encounter_at_risk") and risk == eng.check("find_encounter", {"method": method}, hurt)
    assert eng.check("use_item", {**use, "confirm": True}, hurt) is None
    assert eng.check("use_item", {"item": "Potion", "slot": 1}, hurt) is None
    wild(eng, s, tool="use_item", args=use)
    assert s.of("encounter")[0][1]["method"] == method
    used = eng.check("use_item", {**use, "confirm": True}, hurt)
    assert used.startswith("rule_blocked") and "already used" in used and "find_encounter(purpose" in used


# A12: a battle_end in the log that was never judged (the process died, or after() raised, before the rules' events) ----
def _unjudged(env, whiteout="run_ends", outcome="lost", encounter=False):
    """A log that ends at a battle_end the rules never judged; a fresh engine re-folds it."""
    ext, run = env
    log = [{"id": "g1", "type": "gift", "data": {"personality": 1, "species": 1, "nickname": "Tide"}},
           {"id": "g2", "type": "gift", "data": {"personality": 2, "species": 10, "nickname": "Knot"}},
           {"id": "b1", "type": "battle_start", "data": {"kind": "wild", "opponent": [{"species": 30}], "party": []}}]
    if encounter:
        log.append({"id": "n1", "type": "encounter", "data": {
            "species": 30, "family": 30, "level": 3, "personality": 500, "verdict": "counts", "uses_area": True,
            "area_key": "route-101", "area_name": "Route 101"}})
    else:
        log.append({"id": "f2", "type": "faint", "data": {"personality": 2, "target": {
            "species_id": 10, "nickname": "Knot", "level": 5}, "battle_kind": "wild"}})
    log.append({"id": "x1", "type": "battle_end", "data": {"outcome": outcome}})
    (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    return make_engine(env, whiteout=whiteout), log


def _refold_judged(env, eng, log, s):
    """The judged events written to the log, then folded again by a fresh engine."""
    log = log + [{"id": f"j{i}", "type": c[0], "data": c[1]} for i, c in enumerate(s.calls)]
    (env[1] / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    return RulesEngine(env[1], eng.rules, env[0])


def test_unjudged_lost_battle_ends_the_run_on_refold(env):
    from pipeline.nuzlocke.engine import PLAY_TOOLS
    eng, log = _unjudged(env)
    revived = st(party=[mon(1), mon(2, 10)])          # the white-out healed everyone at a Center
    assert not eng.ledger.run_over                     # the fold alone only closes the battle
    s = Sink()
    eng.judge_tail(revived, s)
    assert s.types() == ["death", "death", "whiteout", "run_end"]
    assert eng.ledger.run_over and all(eng.check(t, {}, revived).startswith("run_over") for t in PLAY_TOOLS)
    again, s2 = _refold_judged(env, eng, log, s), Sink()
    again.judge_tail(revived, s2)
    assert s2.calls == [] and again.ledger.run_over


def test_unjudged_lost_battle_under_penalty_kills_the_fainted(env):
    eng, log = _unjudged(env, "continue_with_penalty")
    s = Sink()
    eng.judge_tail(st(party=[mon(1), mon(2, 10)]), s)
    assert [c[1]["personality"] for c in s.of("death")] == [2] and s.of("death")[0][1]["cause_event"] == "f2"
    assert s.of("whiteout") and not s.of("run_end")
    # gone from the party read now (boxed): its faint still names it
    eng, log = _unjudged(env, "continue_with_penalty")
    s = Sink()
    eng.judge_tail(st(party=[mon(1)]), s)
    d = s.of("death")[0][1]
    assert (d["personality"], d["species"], d["nickname"], d["level"]) == (2, 10, "Knot", 5)
    again, s2 = _refold_judged(env, eng, log, s), Sink()
    again.judge_tail(st(party=[mon(1)]), s2)
    assert s2.calls == []


def test_unjudged_catch_is_a_catch_not_a_gift(env):
    eng, log = _unjudged(env, outcome="caught", encounter=True)
    s = Sink()
    party = st(party=[mon(1), mon(2, 10), mon(500, 30, 3)])
    eng.judge_tail(party, s)
    assert s.types() == ["encounter_end", "catch", "rule_note"] and s.of("catch")[0][1]["in_party"] is True
    assert s.of("rule_note")[0][1]["note"] == "nickname_missing"     # the catch carries only its species name
    eng.after("walk_to", {}, {}, party, party, [], s)
    assert not s.of("gift")
    again, s2 = _refold_judged(env, eng, log, s), Sink()
    again.judge_tail(party, s2)
    assert s2.calls == []


def test_unjudged_loss_with_no_readable_party_says_the_deaths_are_unknown(env):
    eng, _ = _unjudged(env)
    s = Sink()
    eng.judge_tail(None, s)
    assert s.of("rule_note")[0][1]["note"] == "outcome_unknown" and s.of("run_end")
    assert [c[1]["personality"] for c in s.of("death")] == [2]     # the logged faint is a death all the same


def test_judged_log_is_left_alone_on_refold(env):
    eng, s, after = _whiteout_call(env, "continue_with_penalty", [2])     # the live engine judged it
    log = [{"id": f"g{p}", "type": "gift", "data": {"personality": p, "species": 1}} for p in (1, 2, 3, 4)]
    log += [{"id": f"d{p}", "type": "death", "data": {"personality": p}} for p in (1, 3, 4)]
    log += [{"id": "b", "type": "battle_start", "data": {"kind": "trainer"}},
            {"id": "e2", "type": "faint", "data": {"personality": 2, "target": {"species_id": 10}}},
            {"id": "e9", "type": "battle_end", "data": {"outcome": "lost"}}]
    again, s2 = _refold_judged(env, eng, log, s), Sink()
    again.judge_tail(after, s2)
    assert s2.calls == []


def test_unread_state_lets_the_five_gated_tools_go_with_a_checks_not_run_note(env):
    """D-161 / A6: an unread state never refuses these, and never passes silently: after() names the skipped checks."""
    eng = make_engine(env)
    for tool, words in (("heal_at_center", "revived by the nurse"), ("find_encounter", "dead lead"),
                        ("fish", "encounter at risk"), ("grind_party", "dead"), ("grind_battles", "already used")):
        assert eng.check(tool, {}, None) is None, tool
        s = Sink()
        res = eng.after(tool, {}, {"status": "done"}, None, None, [], s)
        note = next(w for w in res["warnings"] if w.startswith("checks_not_run"))
        assert words in note and "get_state" in note, (tool, note)
        assert [c[1]["note"] for c in s.of("rule_note")] == ["checks_not_run"], tool
        assert not eng.after(tool, {}, {"status": "done"}, None, None, [], Sink())["warnings"]   # said once


def test_readable_state_keeps_the_gates_and_adds_no_note(env):
    eng = make_engine(env)
    dead = mon(100, hp=20)
    eng.ledger.dead[eng.ledger.key(dead)] = "e1"
    assert eng.check("heal_at_center", {}, st(party=[dead, mon(101)])).startswith("rule_blocked")
    assert eng.check("find_encounter", {}, st(party=[dead])).startswith("rule_blocked")
    assert eng.check("heal_at_center", {}, st(party=[mon(101)])) is None
    res = eng.after("heal_at_center", {}, {"status": "done"}, st(party=[mon(101)]), st(party=[mon(101)]), [], Sink())
    assert not any(w.startswith("checks_not_run") for w in res["warnings"])


def test_a_map_with_no_wild_table_for_the_method_is_never_unused(env):
    """audit r2 #9: grind in a town with no wild encounters was refused as "area unused" (Lavaridge, item 235)."""
    ext, _ = env
    (ext / "areas.json").write_text(json.dumps({"areas": [
        {"id": "route-101", "name": "Route 101", "maps": ["0.16"], "by_map": {"0.16": ["land", "old_rod"]}},
        {"id": "town", "name": "Town", "maps": ["0.12", "4.0"], "by_map": {"0.12": ["water"]}}]}))
    eng = make_engine(env)
    for map_ in ((4, 0), (0, 12), (9, 9)):                   # no table at all, a water-only map, a map in no area
        assert eng.check("grind_battles", {}, st(map_=map_)) is None
        assert eng.check("find_encounter", {"method": "land", "purpose": "grind"}, st(map_=map_)) is None
    assert eng.check("find_encounter", {"method": "rod", "purpose": "grind"}, st(map_=(0, 12))) is None
    assert "still unused" in eng.check("find_encounter", {"method": "water", "purpose": "grind"}, st(map_=(0, 12)))
    assert "still unused" in eng.check("grind_battles", {}, st())                # a land table, unused: refused as before
    assert "still unused" in eng.check("find_encounter", {"method": "rod", "purpose": "grind"}, st())


@pytest.mark.parametrize("areas", [None, "", "{}", '{"areas": []}'])
def test_with_no_areas_data_a_map_in_no_area_is_still_refused(env, areas):
    """Missing areas data is not "no wild table": every map would read as in no area and grind would spend it."""
    ext, _ = env
    if areas is None:
        (ext / "areas.json").unlink()
    else:
        (ext / "areas.json").write_text(areas)
    eng = make_engine(env)
    assert "still unused" in eng.check("grind_battles", {}, st())
    assert "still unused" in eng.check("find_encounter", {"method": "land", "purpose": "grind"}, st())
    assert make_engine(env).areas == {}


# -- D-177: a gift whose area is used is kept but never fielded ----------------------------------
FULL = [mon(i, 1) for i in range(1, 7)]


def _box_gift(eng, s, pers=77, species=351, name="Doldrums", party=FULL, tool="nickname"):
    ev = {"id": "e50", "type": "nickname", "data": {"personality": pers, "species": species, "name": name}}
    return eng.after(tool, {"name": name}, {}, st(party=party), st(party=party), [ev], s)


def _own(eng, party=FULL):
    for m in party:                                     # caught earlier, elsewhere: none of them is a gift here
        eng.ledger.apply({"id": "e0", "type": "catch", "data": {"personality": m.personality, "species": m.species}})


def _used_area(eng, s, party=FULL):
    _own(eng, party)
    wild(eng, s, party=party)
    end(eng, s, "won", party=party)


def test_a_gift_sent_to_the_pc_on_a_used_area_is_logged_unusable_and_never_fielded(env):
    eng, s = make_engine(env), Sink()
    _used_area(eng, s)
    _box_gift(eng, s)
    g = [c[1] for c in s.of("gift") if c[1]["personality"] == 77]
    assert len(g) == 1
    assert g[0] == {"area_id": "route-101", "area_key": "route-101", "species": 351, "family": 351,
                         "personality": 77, "nickname": "Doldrums", "level": None, "unknown": ["level"],
                         "counts": False, "why": "area already used", "usable": False, "where": "box"}
    led = eng.ledger
    assert led.unusable == {77} and 351 in led.families_caught
    assert RunLedger.from_events({"id": "x", "type": t, "data": d} for t, d, *_ in s.calls).unusable == {77}
    eng.pc_reader = lambda: _pc(mon(77, 351, nick="Doldrums"))
    for tool in ("pc_withdraw", "unbench"):
        why = eng.check(tool, {"box": 1, "box_slot": 1}, st(party=FULL[:5]))
        assert why.startswith("rule_blocked: Doldrums arrived after Route 101's encounter was used") and "(D-177)" in why
    # withdrawn anyway (by hand): ONE gift, never a second one when it shows up in the party
    party = FULL[:5] + [mon(77, 351, nick="Doldrums")]
    eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)
    assert len([c for c in s.of("gift") if c[1]["personality"] == 77]) == 1
    assert eng.check("choose_party", {"slots": [6, 1, 2]}, st(party=party)).startswith("rule_blocked: Doldrums")
    assert eng.check("choose_party", {"slots": [1, 2, 3]}, st(party=party)) is None
    sw = st("battle", party=party, enemy=[mon(500, 10)])
    assert eng.check("battle_turn", {"action": {"switch": 5}}, sw).startswith("rule_blocked: Doldrums")
    assert eng.check("battle_turn", {"action": {"orders": [{"pos": 0, "switch": 5}]}}, sw).startswith("rule_blocked")
    assert eng.check("battle_turn", {"action": {"switch": 1}}, sw) is None


def test_a_gift_sent_to_the_pc_on_an_unused_area_uses_it_and_carries_no_usable_key(env):
    eng, s = make_engine(env), Sink()
    _own(eng)
    _box_gift(eng, s, species=10)
    g = s.of("gift")[-1][1]
    assert g["counts"] is True and g["where"] == "box" and "usable" not in g
    assert eng.ledger.unusable == set() and "route-101" in eng.ledger.areas_used


def test_a_box_arrival_that_is_not_a_gift_is_never_logged_as_one(env):
    """A name given in the party, a catch's name (in the battle's call or while the encounter is open), a PC tool."""
    eng, s = make_engine(env), Sink()
    _used_area(eng, s)
    _box_gift(eng, s, party=FULL[:5] + [mon(77, 351)])                     # named in the party: its party gift only
    assert [c[1].get("where") for c in s.of("gift") if c[1]["personality"] == 77] == [None]
    n = len(s.of("gift"))
    _box_gift(eng, s, pers=78, tool="pc_withdraw")                         # a PC tool moves owned Pokémon only
    wild(eng, s, party=FULL, pers=79)
    _box_gift(eng, s, pers=79, species=10)                                 # the encounter is still open: a catch's name
    assert len(s.of("gift")) == n


def test_a_party_gift_on_a_used_area_is_unusable_and_asks_to_be_deposited(env):
    eng, s = make_engine(env), Sink()
    _used_area(eng, s, party=PARTY)
    eng.after("interact", {}, {}, st(party=PARTY), st(party=PARTY + [mon(2, 10)]), [], s)
    g = s.of("gift")[-1][1]
    assert g["usable"] is False and "where" not in g
    notes = [c[1] for c in s.of("rule_note") if c[1]["note"] == "unusable_in_party"]
    assert len(notes) == 1 and notes[0]["personality"] == 2 and "deposit" in notes[0]["why"]
    assert len(s.of("gift")) == 1
    assert eng.check("party_order", {"slot_a": 1, "slot_b": 2}, st(party=PARTY + [mon(2, 10)])).startswith("rule_blocked")


# A scripted loan (tides-04 e000585 to e000595, a tutorial scene): the game swaps one owned member for another
# character's Pokémon, then gives it back. Built from the event fields the engine sees; names and text are made up.
# made-up numbers and names: nothing from a real run is copied into the repo
OWN_A, OWN_B, LENT = mon(1100000001, 258, 11, nick="Tadpole"), mon(1100000002, 263, 4, nick="Driftwood"), mon(1100000003, 263, 7)
LOAN_EVENTS = [
    {"id": "e000585", "type": "flag_set", "data": {"flags": [728, 889]}},
    {"id": "e000586", "type": "dialogue", "data": {"lines": ["Here, I'll loan you my POKéMON."]}},
    {"id": "e000587", "type": "party_change", "data": {
        "added": [{"personality": LENT.personality, "species": 263, "nickname": "", "level": 7}],
        "removed": [{"personality": OWN_A.personality, "species": 258, "nickname": "Tadpole", "level": 11}],
        "reordered": False}},
]
RETURN_EVENTS = [
    {"id": "e000592", "type": "flag_set", "data": {"flags": [726, 866]}},
    {"id": "e000593", "type": "dialogue", "data": {"lines": ["Here's your POKéMON back."]}},
    {"id": "e000594", "type": "party_change", "data": {
        "added": [{"personality": OWN_A.personality, "species": 258, "nickname": "Tadpole", "level": 11}],
        "removed": [{"personality": LENT.personality, "species": 263, "nickname": "", "level": 7}],
        "reordered": False}},
]


def _loan(eng, s):
    _own(eng, [OWN_A, OWN_B])
    eng.after("interact", {"direction": "left"}, {}, st(party=[OWN_A, OWN_B]), st("dialogue", party=[LENT, OWN_B]),
              LOAN_EVENTS, s)


def test_a_party_swapped_by_a_script_is_a_loan_not_a_gift(env):
    eng, s = make_engine(env), Sink()
    _loan(eng, s)
    assert s.of("gift") == []
    notes = [c[1] for c in s.of("rule_note") if c[1]["note"] == "temporary_party"]
    assert len(notes) == 1
    assert notes[0]["added"] == [{"personality": LENT.personality, "species": 263, "level": 7}]
    assert notes[0]["removed"] == [{"personality": OWN_A.personality, "species": 258}]
    assert "loan" in notes[0]["why"]
    assert "route-101" not in eng.ledger.areas_used and eng.ledger.temporary == {LENT.personality}
    eng.after("walk_to", {}, {}, st(party=[LENT, OWN_B]), st(party=[LENT, OWN_B]), [], s)    # still lent: never a gift
    n = len(s.calls)
    eng.after("advance_dialog", {}, {}, st("dialogue", party=[LENT, OWN_B]), st(party=[OWN_A, OWN_B]),
              RETURN_EVENTS, s)                       # the own party comes back: nothing is caught, given, lost
    assert s.calls[n:] == []
    eng.after("walk_to", {}, {}, st(party=[OWN_A, OWN_B]), st(party=[OWN_A, OWN_B, LENT]), [], s)
    assert s.of("gift") == [] and eng.ledger.temporary == {LENT.personality}    # a loan is never a gift later


def test_a_one_for_one_swap_matching_the_roms_trade_table_is_a_trade_judged_as_a_gift(env):
    """Follow-up item 5 (D-202 item 6): the newcomer carries the trade table's fixed OT id and species, and the one who
    left is the species it asks for: an in-game trade, judged by the gift rules, never a loan. Anything else: as before."""
    ext, _ = env
    (ext / "trades.json").write_text(json.dumps({"addr": "0x08000000", "trades": [
        {"index": 0, "species": 263, "ot_id": 4242, "requested_species": 258}]}))
    traded = NS(**{**vars(mon(1100000009, 263, 7)), "ot_id": 4242})
    eng, s = make_engine(env), Sink()
    _own(eng, [OWN_A, OWN_B])
    eng.after("interact", {}, {}, st(party=[OWN_A, OWN_B]), st("dialogue", party=[traded, OWN_B]), [], s)
    assert not [c for c in s.of("rule_note") if c[1]["note"] == "temporary_party"]
    (g,) = [c[1] for c in s.of("gift")]
    assert g["personality"] == traded.personality and g["in_game_trade"] == {"ot_id": 4242, "gave": {
        "personality": OWN_A.personality, "species": 258}}
    for other in (NS(**{**vars(traded), "ot_id": 4243}), NS(**{**vars(traded), "species": 1})):
        eng, s = make_engine(env), Sink()
        _own(eng, [OWN_A, OWN_B])
        eng.after("interact", {}, {}, st(party=[OWN_A, OWN_B]), st("dialogue", party=[other, OWN_B]), [], s)
        assert [c for c in s.of("rule_note") if c[1]["note"] == "temporary_party"] and not s.of("gift")
    eng, s = make_engine(env), Sink()                   # the one who left is not the asked species: a loan
    _own(eng, [OWN_B, mon(1100000010, 270, 9)])
    eng.after("interact", {}, {}, st(party=[mon(1100000010, 270, 9), OWN_B]), st("dialogue", party=[traded, OWN_B]),
              [], s)
    assert [c for c in s.of("rule_note") if c[1]["note"] == "temporary_party"] and not s.of("gift")


def test_a_plain_gift_with_nobody_removed_is_still_a_gift(env):
    eng, s = make_engine(env), Sink()
    _own(eng, [OWN_A, OWN_B])
    eng.after("interact", {}, {}, st(party=[OWN_A, OWN_B]), st(party=[OWN_A, OWN_B, LENT]), [], s)
    assert len(s.of("gift")) == 1 and s.of("gift")[0][1]["counts"] is True
    assert not [c for c in s.of("rule_note") if c[1]["note"] == "temporary_party"]


def test_an_owned_member_that_fainted_or_went_to_the_pc_makes_no_loan(env):
    eng, s = make_engine(env), Sink()
    _own(eng, [OWN_A, OWN_B])
    eng.after("pc_withdraw", {}, {}, st(party=[OWN_A, OWN_B]), st(party=[LENT, OWN_B]), [], s)
    faint = {"id": "e7", "type": "faint", "data": {"personality": OWN_B.personality, "target": {"species_id": 263}}}
    eng.after("interact", {}, {}, st(party=[OWN_B, LENT]), st(party=[mon(5, 10)]), [faint], s)
    assert eng.ledger.temporary == set()


def test_a_borrowed_pokemon_that_faints_is_no_death_of_ours(env):
    eng, s = make_engine(env), Sink()
    _loan(eng, s)
    foe = [mon(900, 30, 3)]
    start = {"id": "e10", "type": "battle_start", "data": {"kind": "trainer", "opponent": [], "party": []}}
    eng.after("interact", {}, {}, st(party=[LENT, OWN_B]), st("battle", party=[LENT, OWN_B], enemy=foe), [start], s)
    fainted = mon(LENT.personality, 263, 7, hp=0)
    faint = {"id": "e11", "type": "faint", "data": {"personality": LENT.personality, "target": {"species_id": 263}}}
    end_ = {"id": "e12", "type": "battle_end", "data": {"outcome": "won"}}
    eng.after("battle_turn", {}, {}, st("battle", party=[LENT, OWN_B], enemy=foe), st(party=[fainted, OWN_B]),
              [faint, end_], s)
    assert s.of("death") == [] and s.of("gift") == [] and eng.ledger.dead == {}


def test_a_catch_made_during_a_loan_is_a_catch_and_uses_its_area(env):
    eng, s = make_engine(env), Sink()
    _loan(eng, s)
    wild(eng, s, species=10, pers=777, party=[LENT, OWN_B])
    end(eng, s, "caught", party=[LENT, OWN_B], after_party=[LENT, OWN_B, mon(777, 10, 3)])
    assert [c[1]["personality"] for c in s.of("catch")] == [777]
    assert "route-101" in eng.ledger.areas_used and s.of("gift") == []
    assert 777 not in eng.ledger.temporary


def test_a_restart_in_the_middle_of_a_loan_rebuilds_the_same_state(env):
    eng, s = make_engine(env), Sink()
    _loan(eng, s)
    log = [{"id": "e0", "type": "catch", "data": {"personality": m.personality, "species": m.species}}
           for m in (OWN_A, OWN_B)] + [{"id": f"e{i + 1:06d}", "type": c[0], "data": c[1]} for i, c in enumerate(s.calls)]
    (env[1] / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    live = eng.ledger
    eng2 = make_engine(env)
    led = eng2.ledger
    assert (led.temporary, led.party_mons, led.areas_used, led.dead) == \
        (live.temporary, live.party_mons, live.areas_used, live.dead)
    s2 = Sink()
    eng2.after("walk_to", {}, {}, st(party=[LENT, OWN_B]), st(party=[LENT, OWN_B]), [], s2)
    eng2.after("advance_dialog", {}, {}, st("dialogue", party=[LENT, OWN_B]), st(party=[OWN_A, OWN_B]),
               RETURN_EVENTS, s2)
    assert s2.calls == []


# Task 4 review fixes (D-177): an unusable gift
def _unusable_pair(eng, s):
    """[A, the unusable gift 2] on a used route-101."""
    _used_area(eng, s, party=PARTY)
    eng.after("interact", {}, {}, st(party=PARTY), st(party=PARTY + [mon(2, 10, nick="Gale")]), [], s)
    assert eng.ledger.unusable == {2}


GIFT_WARNING = UNUSABLE_GIFT.format("Gale")


def test_an_unusable_gift_in_the_party_is_told_to_be_boxed_and_one_in_the_box_is_not(env):
    eng, s = make_engine(env), Sink()
    _used_area(eng, s, party=PARTY)
    res = eng.after("interact", {}, {}, st(party=PARTY), st(party=PARTY + [mon(2, 10, nick="Gale")]), [], s)
    assert GIFT_WARNING in res["warnings"]
    eng2, s2 = make_engine(env), Sink()
    _used_area(eng2, s2)
    res = _box_gift(eng2, s2)
    assert s2.of("gift")[-1][1]["where"] == "box" and eng2.ledger.unusable == {77}
    assert not [w for w in res["warnings"] if "unusable gift" in w]


def test_a_forced_switch_to_the_only_living_unusable_gift_goes_through_and_ends_the_run(env):
    eng, s = make_engine(env), Sink()
    _unusable_pair(eng, s)
    foe = [mon(500, 10)]
    live = st("battle", party=[mon(100, 1, 5), mon(2, 10, nick="Gale")], enemy=foe)
    assert eng.check("battle_turn", {"action": {"switch": 1}}, live).startswith("rule_blocked: Gale")   # A alive: refused
    third = st("battle", party=[mon(100, 1, 5, hp=0), mon(2, 10, nick="Gale"), mon(3, 30)], enemy=foe)
    _own(eng, [mon(3, 30)])
    assert eng.check("battle_turn", {"action": {"switch": 1}}, third).startswith("rule_blocked: Gale")  # another one lives
    fainted = st("battle", party=[mon(100, 1, 5, hp=0), mon(2, 10, nick="Gale")], enemy=foe)
    assert eng.check("battle_turn", {"action": {"switch": 1}}, fainted) is None
    eng.after("battle_turn", {"action": {"switch": 1}}, {"status": "done", "switched_in": {"personality": 2}},
              fainted, fainted, [], s)
    assert [c[1] for c in s.of("run_end")] == [
        {"status": "lost", "why": "only unusable gifts were left: the game sent one out (D-177, D-206)"}]
    assert not [c for c in s.of("rule_note") if c[1]["note"] == "unusable_fielded_forced"]
    eng.after("battle_turn", {}, {"status": "done"}, fainted, fainted, [], s)      # logged once
    assert len(s.of("run_end")) == 1


@pytest.mark.parametrize("restart", [False, True])
def test_a_forced_switch_never_played_does_not_end_the_run_on_a_later_turn(env, restart):
    eng, s = make_engine(env), Sink()
    _unusable_pair(eng, s)
    fainted = st("battle", party=[mon(100, 1, 5, hp=0), mon(2, 10, nick="Gale")], enemy=[mon(500, 10)])
    assert eng.check("battle_turn", {"action": {"switch": 1}}, fainted) is None
    # the call is refused for another reason, or the tool raises: its after never runs
    if restart:
        eng.reload()
    else:
        assert eng.check("battle_turn", {"action": {"move": 0}}, fainted) is None
    eng.after("battle_turn", {"action": {"move": 0}}, {"status": "done"}, fainted, fainted, [], s)
    assert not s.of("run_end")


def test_an_unusable_lead_is_refused_where_a_dead_lead_is(env):
    eng, s = make_engine(env), Sink()
    _unusable_pair(eng, s)
    lead_gift = st(map_=(0, 17), party=[mon(2, 10, nick="Gale"), mon(100, 1, 5)])
    for tool in ("find_encounter", "fish"):
        assert eng.check(tool, {}, lead_gift).startswith("rule_blocked: Gale")
    assert eng.check("find_encounter", {}, st(map_=(0, 17), party=[mon(100, 1, 5), mon(2, 10)])) is None
    assert "unusable gift" in eng.walk_encounter(lead_gift)
    assert eng.check("grind_party", {}, st(party=[mon(100, 1, 5), mon(2, 10, nick="Gale")])).startswith(
        "rule_blocked: Gale (party slot 1) arrived")              # task 30 fault 8: two of one name are told apart


def test_a_box_name_after_an_unread_catch_is_that_catch_not_a_second_gift(env):
    eng, s = make_engine(env), Sink()
    _own(eng)
    wild(eng, s, species=10, pers=None, party=FULL)
    end(eng, s, "caught", party=FULL)
    assert s.of("catch")[-1][1]["personality"] is None
    _box_gift(eng, s, pers=777, species=10, name="Squall")                 # named in a later call, in the box
    assert s.of("gift") == []
    note = [c[1] for c in s.of("rule_note") if c[1]["note"] == "catch_named_in_box"]
    assert len(note) == 1 and note[0]["unknown"] == ["identity"] and note[0]["personality"] == 777
    led = eng.ledger
    assert led.party_mons[777]["via"] == "catch" and led.unusable == set() and led.catch_unread is None
    eng.pc_reader = lambda: _pc(mon(777, 10, nick="Squall"))
    assert eng.check("pc_withdraw", {"box": 1, "box_slot": 1}, st(party=FULL[:5])) is None
    refold = RunLedger.from_events({"id": f"e{i}", "type": t, "data": d} for i, (t, d, *_) in enumerate(s.calls))
    assert refold.party_mons[777]["via"] == "catch"
    _box_gift(eng, s, pers=778, species=351, name="Doldrums")              # the next box name is a gift as before
    assert [c[1]["personality"] for c in s.of("gift")] == [778]


def test_with_gifts_not_using_areas_no_gift_is_unusable(env):
    eng, s = make_engine(env, encounters={"static_and_gift_count": False}), Sink()
    _used_area(eng, s, party=PARTY)
    eng.ledger.unusable.add(2)            # an older log's mark: the rule decides now
    assert eng._unusable(mon(2, 10)) is None
    assert eng.check("party_order", {"slot_a": 1, "slot_b": 2}, st(party=PARTY + [mon(2, 10)])) is None


# Task 5 and Task 4 review fixes
def _all_lent(eng, s):
    """The whole party lent: OWN_A swapped for LENT."""
    _own(eng, [OWN_A])
    eng.after("interact", {}, {}, st(party=[OWN_A]), st("dialogue", party=[LENT]), LOAN_EVENTS, s)
    assert eng.ledger.temporary == {LENT.personality}


def _lose(eng, s, party_before, party_after, faint_pers=None):
    foe = [mon(900, 30, 3)]
    start = {"id": "e20", "type": "battle_start", "data": {"kind": "trainer", "opponent": [], "party": []}}
    eng.after("interact", {}, {}, st(party=party_before), st("battle", party=party_before, enemy=foe), [start], s)
    evs = ([{"id": "e21", "type": "faint", "data": {"personality": faint_pers, "target": {"species_id": 263}}}]
           if faint_pers else []) + [{"id": "e22", "type": "battle_end", "data": {"outcome": "lost"}}]
    eng.after("battle_turn", {}, {}, st("battle", party=party_before, enemy=foe), st(party=party_after), evs, s)


def test_a_loss_with_only_borrowed_pokemon_is_no_whiteout(env):
    eng, s = make_engine(env), Sink()
    _all_lent(eng, s)
    _lose(eng, s, [LENT], [mon(LENT.personality, 263, 7, hp=0)], LENT.personality)
    assert not s.of("whiteout") and not s.of("run_end") and not s.of("death")
    assert [c[1]["note"] for c in s.of("rule_note")].count("lost_with_temporary_party") == 1


def test_a_loss_with_our_own_party_still_ends_the_run(env):
    eng, s = make_engine(env), Sink()
    _own(eng, [OWN_A])
    _lose(eng, s, [OWN_A], [mon(OWN_A.personality, 258, 11, hp=0)], OWN_A.personality)
    assert s.of("whiteout") and s.of("run_end")[0][1]["status"] == "lost"
    assert "lost_with_temporary_party" not in [c[1]["note"] for c in s.of("rule_note")]


def test_a_fainted_borrowed_pokemon_is_never_fielded_again_even_after_a_refold(env):
    eng, s = make_engine(env), Sink()
    _loan(eng, s)
    foe = [mon(900, 30, 3)]
    start = {"id": "e10", "type": "battle_start", "data": {"kind": "trainer", "opponent": [], "party": []}}
    eng.after("interact", {}, {}, st(party=[LENT, OWN_B]), st("battle", party=[LENT, OWN_B], enemy=foe), [start], s)
    faint = {"id": "e11", "type": "faint", "data": {"personality": LENT.personality, "target": {"species_id": 263}}}
    eng.after("battle_turn", {}, {}, st("battle", party=[LENT, OWN_B], enemy=foe),
              st(party=[mon(LENT.personality, 263, 7, hp=0), OWN_B]),
              [faint, {"id": "e12", "type": "battle_end", "data": {"outcome": "won"}}], s)
    healed = st("battle", party=[OWN_B, LENT], enemy=foe)                        # a nurse healed it
    assert eng.check("battle_turn", {"action": {"switch": 1}}, healed).startswith("rule_blocked")
    assert s.of("death") == []
    assert eng.check("heal_at_center", {}, st(party=[OWN_B, mon(LENT.personality, 263, 7, hp=0)])) is None
    log = [{"id": "e0", "type": "catch", "data": {"personality": m.personality, "species": m.species}}
           for m in (OWN_A, OWN_B)] + [{"id": f"e{i + 1:06d}", "type": c[0], "data": c[1]} for i, c in enumerate(s.calls)]
    log += [{"id": "e900", "type": "faint", "data": faint["data"]}]       # the recorder's faint is in the log too
    (env[1] / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    assert make_engine(env).check("battle_turn", {"action": {"switch": 1}}, healed).startswith("rule_blocked")


def _two_unusable(eng, s):
    _unusable_pair(eng, s)
    eng.after("interact", {}, {}, st(party=PARTY + [mon(2, 10, nick="Gale")]),
              st(party=PARTY + [mon(2, 10, nick="Gale"), mon(4, 12, nick="Gust")]), [], s)
    assert eng.ledger.unusable == {2, 4}


def test_a_switch_between_two_unusable_gifts_is_refused_when_voluntary_and_goes_through_when_forced(env):
    eng, s = make_engine(env), Sink()
    _two_unusable(eng, s)
    foe = [mon(500, 10)]
    both = st("battle", party=[mon(100, 1, 5, hp=0), mon(2, 10, nick="Gale"), mon(4, 12, nick="Gust")], enemy=foe)
    # who is on the field unread: another living one in the party, refused
    assert eng.check("battle_turn", {"action": {"switch": 2}}, both).startswith("rule_blocked: Gust")
    eng.active_reader = lambda: {None: 2}            # Gale, sent in by force, is out and alive: voluntary
    assert eng.check("battle_turn", {"action": {"switch": 2}}, both).startswith("rule_blocked: Gust")
    eng.active_reader = lambda: {None: 100}          # the lead fainted: forced, and only unusable gifts are left
    assert eng.check("battle_turn", {"action": {"switch": 2}}, both) is None
    _own(eng, [mon(3, 30)])                          # a usable one on the bench: refused
    three = st("battle", party=[mon(100, 1, 5, hp=0), mon(2, 10), mon(4, 12, nick="Gust"), mon(3, 30)], enemy=foe)
    assert eng.check("battle_turn", {"action": {"switch": 2}}, three).startswith("rule_blocked: Gust")


def test_a_double_battles_forced_switch_is_judged_by_the_bench(env):
    eng, s = make_engine(env), Sink()
    _unusable_pair(eng, s)
    _own(eng, [mon(3, 30)])
    dbl = st("battle", party=[mon(100, 1, 5), mon(3, 30, hp=0), mon(2, 10, nick="Gale")], enemy=[mon(500, 10)])
    dbl.battle_format = "double"
    order = {"action": {"orders": [{"pos": "right", "switch": 2}]}}
    assert eng.check("battle_turn", order, dbl).startswith("rule_blocked: Gale")      # who is on the field: unread
    eng.active_reader = lambda: {"left": 100, "right": 3}
    assert eng.check("battle_turn", order, dbl) is None                                # the left one is on the field
    left = {"action": {"orders": [{"pos": "left", "switch": 2}]}}                      # its own seat is alive
    assert eng.check("battle_turn", left, dbl).startswith("rule_blocked: Gale")


def test_a_switch_refused_on_a_bad_party_read_names_the_read(env):
    eng, s = make_engine(env), Sink()
    _unusable_pair(eng, s)
    bad = st("battle", party=[mon(100, 1, 5, hp=0), mon(2, 10, nick="Gale"), NS()], enemy=[mon(500, 10)])
    why = eng.check("battle_turn", {"action": {"switch": 1}}, bad)
    assert why.startswith("rule_check_failed") and "could not be read" in why and "D-177" not in why


def _unread_catch(eng, s):
    _own(eng)
    wild(eng, s, species=10, pers=None, party=FULL)                       # enemy level 3
    end(eng, s, "caught", party=FULL)
    assert eng.ledger.catch_unread is not None


def test_a_box_name_of_another_level_or_a_later_call_is_a_gift_not_the_unread_catch(env):
    eng, s = make_engine(env), Sink()
    _unread_catch(eng, s)
    ev = {"id": "e50", "type": "nickname", "data": {"personality": 777, "species": 10, "name": "Squall", "level": 9}}
    eng.after("nickname", {}, {}, st(party=FULL), st(party=FULL), [ev], s)
    assert [c[1]["personality"] for c in s.of("gift")] == [777]
    assert eng.ledger.catch_unread is None                                 # its one judging call is over
    eng2, s2 = make_engine(env), Sink()
    _unread_catch(eng2, s2)
    eng2.after("walk_to", {}, {}, st(party=FULL), st(party=FULL), [], s2)   # a call in between closes the window
    _box_gift(eng2, s2, pers=777, species=10, name="Squall")
    assert [c[1]["personality"] for c in s2.of("gift")] == [777]


def test_an_unread_catch_seen_in_the_party_is_that_catch_not_a_gift(env):
    eng, s = make_engine(env), Sink()
    party = FULL[:5]
    _own(eng, party)
    wild(eng, s, species=10, pers=None, party=party)
    end(eng, s, "caught", party=party)
    eng.after("walk_to", {}, {}, st(party=party), st(party=party + [mon(777, 10, 3)]), [], s)
    assert s.of("gift") == []
    note = [c[1] for c in s.of("rule_note") if c[1]["note"] == "catch_seen_in_party"]
    assert len(note) == 1 and note[0]["personality"] == 777 and note[0]["unknown"] == ["identity"]
    assert eng.ledger.party_mons[777]["via"] == "catch"


def test_an_unread_catch_seen_in_the_party_with_its_species_name_is_still_owed_a_nickname(env):
    eng, s = make_engine(env), Sink()
    log = _logged(eng)
    party = FULL[:5]
    _own(eng, party)
    wild(eng, s, species=10, pers=None, party=party)
    end(eng, s, "caught", party=party)
    default = eng.species[10]["name"].upper()
    eng.after("walk_to", {}, {}, st(party=party), st(party=party + [mon(777, 10, 3, nick=default)]), [], s)
    note = [c[1] for c in s.of("rule_note") if c[1]["note"] == "catch_seen_in_party"]
    assert len(note) == 1 and note[0]["name"] is None
    assert [c[1]["personality"] for c in s.of("rule_note") if c[1]["note"] == "nickname_missing"] == [777]
    assert 777 in eng.ledger.unnamed and default not in eng.ledger.nicknames
    _same_as_refold(eng, env, log)


def test_the_unread_catch_window_closes_the_same_live_and_on_a_refold_across_a_refused_call(env):
    """A refused call writes goal_end but no rules pass: it neither closes the window live nor on a re-fold."""
    eng, s = make_engine(env), Sink()
    log = _logged(eng)
    party = FULL[:5]
    _own(eng, party)
    wild(eng, s, species=10, pers=None, party=party)
    end(eng, s, "caught", party=party)
    log.append({"id": "g1", "type": "goal_end", "data": {"tool": "use_item", "status": "failed", "reason": "rule_blocked"}})
    assert eng.ledger.catch_unread is not None
    _same_as_refold(eng, env, log)
    n = len(s.calls)
    eng.after("walk_to", {}, {}, st(party=party), st(party=party), [], s)      # its judging call: closed, logged
    assert [c[1]["note"] for c in s.calls[n:]] == ["catch_unread_closed"] and eng.ledger.catch_unread is None
    _same_as_refold(eng, env, log)


def _logged(eng):
    """Every event the live ledger folds, in its order: the log a restart would re-fold."""
    log, apply = [], eng.ledger.apply
    eng.ledger.apply = lambda ev: (log.append(ev), apply(ev))
    return log


def _same_as_refold(eng, env, log):
    """The whole ledger re-folded from the log equals the live one (events compared by id)."""
    (env[1] / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))

    def norm(led):
        v = dict(vars(led))
        v.pop("apply", None)
        if v.get("tail"):
            v["tail"] = {**v["tail"], "end": v["tail"]["end"].get("id"), "faints": [f.get("id") for f in v["tail"]["faints"]]}
        v["_battle_faints"] = [f.get("id") for f in v["_battle_faints"]]
        v["_enc_area"] = sorted(v["_enc_area"].values(), key=str)
        v.pop("area_of_map", None)
        return v
    a, b = norm(eng.ledger), norm(make_engine(env).ledger)
    diff = {k: (a[k], b.get(k)) for k in a if a[k] != b.get(k)}
    assert not diff, diff


def test_a_newcomer_seen_after_an_unread_party_beside_a_missing_member_is_a_gift_that_says_loan_or_gift(env):
    eng, s = make_engine(env), Sink()
    _own(eng, [OWN_A, OWN_B])
    eng.after("interact", {}, {}, None, st(party=[LENT, OWN_B]), [], s)        # the first call after a restart
    g = s.of("gift")
    assert len(g) == 1 and g[0][1]["personality"] == LENT.personality and g[0][1]["unknown"] == ["loan_or_gift"]
    eng2, s2 = make_engine(env), Sink()
    _own(eng2, [OWN_A, OWN_B])
    eng2.after("interact", {}, {}, None, st(party=[OWN_A, OWN_B, LENT]), [], s2)   # every owned one is here
    assert "unknown" not in s2.of("gift")[0][1]


@pytest.mark.parametrize("boxed_by", ["pc_deposit", "catch_to_pc", "withdrawn_again"])
def test_a_gift_after_an_unread_party_says_loan_or_gift_only_when_a_party_member_is_missing(env, boxed_by):
    eng, s = make_engine(env), Sink()
    log = _logged(eng)
    _own(eng, [OWN_B])
    led, new = eng.ledger, mon(500, 10, 3)
    if boxed_by == "catch_to_pc":           # caught with a full party: straight to the PC
        led.apply({"id": "e1", "type": "catch", "data": {"personality": OWN_A.personality, "species": OWN_A.species,
                                                          "in_party": False}})
    else:
        _own(eng, [OWN_A])
        led.apply({"id": "e1", "type": "pc_deposit", "data": {"personality": OWN_A.personality, "species": OWN_A.species}})
    if boxed_by == "withdrawn_again":
        led.apply({"id": "e2", "type": "pc_withdraw", "data": {"personality": OWN_A.personality, "species": OWN_A.species}})
    eng.after("interact", {}, {}, None, st(party=[OWN_B, new]), [], s)        # the first call after a restart
    gift = s.of("gift")[0][1]
    assert ("unknown" in gift) == (boxed_by == "withdrawn_again")
    _same_as_refold(eng, env, log)


def test_an_unnamed_pokemon_that_evolved_and_died_has_one_name():      # task 30 fault 14
    """The game renames an unnamed Pokémon when it evolves: the ledger's name (state.json's dead) follows, as the
    cast and the recap (the death's own name) do; a nicknamed one keeps its name."""
    evs = [{"id": "e1", "type": "gift", "data": {"personality": 5, "species": 261, "nickname": "Poochyena", "family": 261}},
           {"id": "e2", "type": "gift", "data": {"personality": 6, "species": 261, "nickname": "Bollard", "family": 261}},
           {"id": "e3", "type": "evolution", "data": {"decision": "allow", "from": "Poochyena", "to": "Mightyena",
                                                      "to_species": 262, "personality": 5}},
           {"id": "e4", "type": "evolution", "data": {"decision": "allow", "from": "Poochyena", "to": "Mightyena",
                                                      "to_species": 262, "personality": 6}},
           {"id": "e5", "type": "death", "data": {"personality": 5, "species": 262, "nickname": "Mightyena"}}]
    led = RunLedger.from_events(evs)
    assert led.summary()["dead"] == ["Mightyena"] and led.party_mons[6]["nickname"] == "Bollard"


def test_an_old_logs_area_key_from_before_the_gender_signs_still_spends_the_area(env):
    """Fix wave round 5, item 4: area_info mapped old ids but the engine compared raw keys, so a re-extracted ROM
    (nidoran-nest -> nidoran-m-nest) let a second encounter through."""
    ext, run = env
    (ext / "areas.json").write_text(json.dumps({"areas": [
        {"id": "nidoran-m-nest", "name": "Nidoran♂ Nest", "mapsec": 5, "maps": ["0.5"]},
        {"id": "nidoran-f-nest", "name": "Nidoran♀ Nest", "mapsec": 6, "maps": ["0.6"]}]}))
    evs = [{"id": "e000001", "type": "encounter", "data": {"area_key": "nidoran-nest", "uses_area": True}},
           {"id": "e000002", "type": "catch", "data": {"encounter": "e000001", "personality": 7, "species": 10,
                                                        "nickname": "Kelp"}}]
    (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs))
    eng = make_engine(env)
    assert eng.ledger.areas_used == {"nidoran-m-nest": "e000001"}
    assert eng._slot_used((0, 5), "land") and not eng._slot_used((0, 6), "land")
    assert eng.ledger.party_mons[eng.ledger.key({"personality": 7, "species": 10})]["area_key"] == "nidoran-m-nest"


def test_an_old_area_id_that_is_also_a_current_id_keeps_its_own_area(env):
    """Follow-up item 7: "Nidoran Nest" (current id nidoran-nest) next to "Nidoran♂ Nest" with the lower mapsec (old id
    nidoran-nest): the current area wins, its used key is never moved to the other area."""
    ext, run = env
    (ext / "areas.json").write_text(json.dumps({"areas": [
        {"id": "nidoran-m-nest", "name": "Nidoran♂ Nest", "mapsec": 5, "maps": ["0.5"]},
        {"id": "nidoran-nest", "name": "Nidoran Nest", "mapsec": 7, "maps": ["0.7"]}]}))
    evs = [{"id": "e000001", "type": "encounter", "data": {"area_key": "nidoran-nest", "uses_area": True}}]
    (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs))
    eng = make_engine(env)
    assert eng.ledger.areas_used == {"nidoran-nest": "e000001"}
    assert eng._slot_used((0, 7), "land") and not eng._slot_used((0, 5), "land")


# fix round 6 fix wave: D-209 (an unusable gift sent out at a battle's start; the forced case by the white-out rule)
def _gift_start(eng, s, on, kind="trainer"):
    """A battle begins with [A, the unusable gift Gale] and `on` (active_reader's answer, or an exception) on the field."""
    _unusable_pair(eng, s)
    party = [mon(100, 1, 5), mon(2, 10, nick="Gale")]

    def read():
        if isinstance(on, Exception):
            raise on
        return on
    eng.active_reader = read
    start = {"id": "e30", "type": "battle_start", "data": {"kind": kind, "opponent": [], "party": []}}
    eng.after("walk_to", {}, {}, st(party=party), st("battle", party=party, enemy=[mon(900, 30)]), [start], s)
    return party


def test_an_unusable_gift_sent_out_at_a_battles_start_fights_and_is_boxed_right_after(env):
    eng, s = make_engine(env), Sink()
    party = _gift_start(eng, s, {"left": 100, "right": 2})
    notes = [c[1] for c in s.of("rule_note") if c[1]["note"] == "unusable_fielded"]
    assert len(notes) == 1 and notes[0]["personality"] == 2 and "D-209" in notes[0]["why"]
    assert not s.of("run_end")
    live = st("battle", party=party, enemy=[mon(900, 30)])
    live.battle_format = "double"
    assert eng.check("battle_turn", {"action": {"orders": [{"pos": "right", "move": 0}]}}, live) is None   # it may act
    res = eng.after("battle_turn", {}, {}, live, live, [], s)
    assert not [w for w in res["warnings"] if "D-209" in w]                       # not during the battle
    res = eng.after("battle_turn", {}, {}, live, st(party=party),
                    [{"id": "e31", "type": "battle_end", "data": {"outcome": "won"}}], s)
    assert [w for w in res["warnings"] if "D-209" in w and "pc_deposit" in w]
    here = st(map_=(0, 17), party=party)
    for tool, args in (("find_encounter", {}), ("fish", {}), ("walk_to", {"fight_trainers": True}),
                       ("travel_to", {"fight_trainers": True}), ("step", {"fight_trainers": True})):
        assert eng.check(tool, args, here).startswith("rule_blocked: Gale"), tool
    assert eng.check("grind_party", {}, here).startswith("rule_blocked: Gale")
    assert eng.check("walk_to", {}, here) is None and eng.check("travel_to", {"target": "pokemon_center"}, here) is None
    assert "D-209" not in (eng.check("pc_deposit", {"slot": 2}, here) or "")       # the PC rules alone judge it
    refold = RunLedger.from_events({"id": f"e{i}", "type": t, "data": d} for i, (t, d, *_) in enumerate(s.calls))
    assert refold.fielded == {2}
    boxed = st(map_=(0, 17), party=party[:1])                                     # deposited: battles open again
    assert eng.check("find_encounter", {"confirm": True}, boxed) is None
    assert not [w for w in eng.after("walk_to", {}, {}, boxed, boxed, [], s)["warnings"] if "D-209" in w]


def test_a_gift_not_on_the_field_or_an_unread_field_refuses_nothing(env):
    eng, s = make_engine(env), Sink()
    party = _gift_start(eng, s, {None: 100})                                      # singles: A leads, the gift waits
    assert not [c for c in s.of("rule_note") if c[1]["note"] == "unusable_fielded"]
    eng2, s2 = make_engine(env), Sink()
    _gift_start(eng2, s2, RuntimeError("unread"))
    notes = [c[1] for c in s2.of("rule_note") if c[1]["note"] == "unusable_fielded"]
    assert len(notes) == 1 and notes[0]["unknown"] == ["on_field"] and "personality" not in notes[0]
    assert eng2.ledger.fielded == set()
    assert eng2.check("walk_to", {"fight_trainers": True}, st(party=party)) is None


def test_yes_at_use_next_with_only_unusable_gifts_left_is_refused(env):
    eng, s = make_engine(env), Sink()
    _unusable_pair(eng, s)
    wild(eng, s, party=[mon(100, 1, 5), mon(2, 10, nick="Gale")], map_=(0, 17))
    fainted = st("battle", map_=(0, 17), party=[mon(100, 1, 5, hp=0), mon(2, 10, nick="Gale")], enemy=[mon(500, 10)])
    why = eng.check("answer_prompt", {"answer": "yes"}, fainted)
    assert why.startswith("rule_blocked") and "answer no" in why
    assert eng.check("answer_prompt", {"answer": "no"}, fainted) is None
    eng.active_reader = lambda: {None: 2}             # the gift itself is out and alive: no Use next prompt
    assert eng.check("answer_prompt", {"answer": "yes"}, fainted) is None
    eng.active_reader = lambda: {None: 100}
    assert eng.check("answer_prompt", {"answer": "yes"}, fainted).startswith("rule_blocked")
    _own(eng, [mon(3, 30)])                           # a usable one alive: yes may send it
    three = st("battle", map_=(0, 17), party=[mon(100, 1, 5, hp=0), mon(2, 10), mon(3, 30)], enemy=[mon(500, 10)])
    assert eng.check("answer_prompt", {"answer": "yes"}, three) is None


@pytest.mark.parametrize("whiteout,partner,ends", [("run_ends", False, True), ("continue_with_penalty", False, False),
                                                   ("run_ends", True, False)])
def test_the_forced_gift_send_out_follows_the_white_out_rule(env, whiteout, partner, ends):
    eng, s = make_engine(env, whiteout=whiteout), Sink()
    _unusable_pair(eng, s)
    fainted = st("battle", party=[mon(100, 1, 5, hp=0), mon(2, 10, nick="Gale")], enemy=[mon(500, 10)])
    if partner:
        fainted.battle_format = "partner"
        eng.active_reader = lambda: {"left": 100, "right": 900}
    act = {"action": {"orders": [{"pos": "left", "switch": 1}]}} if partner else {"action": {"switch": 1}}
    assert eng.check("battle_turn", act, fainted) is None
    sent = {"left": {"personality": 2}} if partner else {"personality": 2}
    eng.after("battle_turn", act, {"status": "done", "switched_in": sent}, fainted, fainted, [], s)
    assert bool(s.of("run_end")) is ends
    notes = [c[1] for c in s.of("rule_note") if c[1]["note"] == "unusable_fielded_forced"]
    assert len(notes) == (0 if ends else 1)


def test_a_forced_switch_that_did_not_bring_the_gift_in_does_not_end_the_run(env):
    eng, s = make_engine(env), Sink()
    _unusable_pair(eng, s)
    fainted = st("battle", party=[mon(100, 1, 5, hp=0), mon(2, 10, nick="Gale")], enemy=[mon(500, 10)])
    assert eng.check("battle_turn", {"action": {"switch": 1}}, fainted) is None
    eng.after("battle_turn", {"action": {"switch": 1}}, {"status": "interrupted"}, fainted, fainted, [], s)
    assert not s.of("run_end")


# D-330: rules.yaml encounters.exempt_maps
EXEMPT = {"encounters": {"exempt_maps": {"1.1": "Scuba Safari"}}}


def test_an_exempt_map_catch_uses_no_area_is_no_dupe_and_stays_boxed(env):
    eng, s = make_engine(env, **EXEMPT), Sink()
    _own(eng)
    wild(eng, s, map_=(0, 17), party=FULL)
    end(eng, s, "won", map_=(0, 17), party=FULL)        # route-102's encounter is spent
    assert "route-102" in eng.ledger.areas_used
    wild(eng, s, species=10, map_=(1, 1), pers=900, party=FULL)      # 1.1 is in route-102 and exempt
    enc = s.of("encounter")[-1][1]
    assert enc["verdict"] == "exempt" and enc["uses_area"] is False and enc["exempt"] == "Scuba Safari"
    assert "uses no area" in enc["why"]
    assert eng.check("catch", {}, st("battle", party=FULL)) is None    # allowed though the area is used
    r = end(eng, s, "caught", map_=(1, 1), party=FULL, after_party=FULL[:5] + [mon(900, 10, nick="Argo")])
    assert s.of("catch")[-1][1]["exempt"] == "Scuba Safari"
    led = eng.ledger
    assert 900 in led.exempt and 10 not in led.families_caught and list(led.areas_used) == ["route-102"]
    assert any("exempt catch" in w and "pc_deposit" in w for w in r["warnings"])    # in the party: deposit it
    # a re-fold of the log keeps the mark
    refold = RunLedger.from_events({"id": f"x{i}", "type": t, "data": d} for i, (t, d, *_) in enumerate(s.calls))
    assert 900 in refold.exempt and 10 not in refold.families_caught
    # benched for good: neither withdrawn nor unbenched
    eng.pc_reader = lambda: _pc(mon(900, 10, nick="Argo"))
    for tool in ("pc_withdraw", "unbench"):
        assert eng.check(tool, {"box": 1, "box_slot": 1}, st(party=FULL[:5])).startswith("rule_blocked: exempt_catch")
    # its family is no dupe in a fresh area
    wild(eng, s, species=10, map_=(0, 16), pers=901, party=FULL)
    assert s.of("encounter")[-1][1]["verdict"] == "counts"


def test_a_non_exempt_map_and_rules_without_the_key_are_unchanged(env):
    for rules in (EXEMPT, {}):
        eng, s = make_engine(env, **rules), Sink()
        assert eng.rules.exempt_maps == ({"1.1": "Scuba Safari"} if rules else {})
        wild(eng, s, species=10, map_=(0, 17))
        assert s.of("encounter")[-1][1]["verdict"] == "counts"
        end(eng, s, "caught", map_=(0, 17))
        wild(eng, s, species=30, map_=(0, 17), pers=501)
        assert s.of("encounter")[-1][1]["verdict"] == "area_used"


def test_exempt_maps_ids_must_be_quoted_strings(env):
    with pytest.raises(ValueError, match="quoted"):
        make_engine(env, encounters={"exempt_maps": {0.57: "Scuba Safari"}})


# D-330 independent tester additions: the real run's flow (Pacifidlog spent, exempt map "0.57", Master Ball only)
def _pacifidlog(env, extra_maps=("0.57",)):
    ext, _ = env
    (ext / "areas.json").write_text(json.dumps({"areas": [
        {"id": "pacifidlog", "name": "Pacifidlog Town", "maps": ["0.56", *extra_maps]},
        {"id": "route-102", "name": "Route 102", "maps": ["0.17"]}]}))


MASTER = {**NO_BALLS, "Poké Balls": [{"id": 1, "name": "Master Ball", "qty": 1}]}
PARTY5 = [mon(i, 1) for i in range(1, 6)]


@pytest.mark.parametrize("in_area", [True, False])
@pytest.mark.parametrize("gifts_count", [True, False])
def test_the_real_runs_flow_end_to_end(env, in_area, gifts_count):
    _pacifidlog(env, ("0.57",) if in_area else ())
    eng, s = make_engine(env, encounters={"exempt_maps": {"0.57": "Scuba Safari"}, "static_and_gift_count": gifts_count}), Sink()
    eng.bag_reader = lambda: MASTER
    _own(eng, PARTY5)
    wild(eng, s, map_=(0, 56), party=PARTY5)
    end(eng, s, "won", map_=(0, 56), party=PARTY5)                    # Pacifidlog's encounter is spent
    led = eng.ledger
    areas, fams = dict(led.areas_used), set(led.families_caught)
    assert "pacifidlog" in areas
    r = wild(eng, s, species=10, map_=(0, 57), pers=900, party=PARTY5, tool="interact")
    assert r["verdict"] == "exempt" and "note" not in r              # no "one encounter" note
    assert eng.check("catch", {"ball": "Master Ball"}, st("battle", (0, 57), PARTY5, [mon(900, 10)])) is None
    pty = PARTY5 + [mon(900, 10, nick="Argo")]
    r = end(eng, s, "caught", map_=(0, 57), party=PARTY5, after_party=pty)
    assert [w for w in r["warnings"] if "exempt catch" in w and "pc_deposit" in w]
    assert not s.of("gift") and not s.of("death") and not s.of("run_end")
    assert not [c for c in s.of("rule_note") if c[1]["note"] != "nickname_missing"]
    assert dict(led.areas_used) == areas and led.families_caught == fams and not led.dead and not led.run_over
    assert 900 in led.exempt
    eng.after("nickname", {"name": "Argo"}, {}, st(party=pty), st(party=pty),
              [{"id": "e60", "type": "nickname", "data": {"personality": 900, "species": 10, "name": "Argo"}}], s)
    assert eng.check("nickname", {"name": "argo"}, st(party=pty)).startswith("rule_blocked")
    # in the party: it cannot lead, switch in, be chosen; deposit is allowed
    p6 = st(party=pty, map_=(0, 57))
    assert "exempt_catch" in eng.check("party_order", {"slot_a": 1, "slot_b": 6}, p6)
    assert "exempt_catch" in eng.check("choose_party", {"slots": [6]}, p6)
    assert eng.check("battle_turn", {"action": {"switch": 5}}, st("battle", party=pty, enemy=[mon(5, 10)])).startswith("rule_blocked")
    eng.pc_reader = lambda: _pc()
    assert eng.check("pc_deposit", {"slot": 6, "box": 1}, p6) is None
    eng.after("pc_deposit", {"slot": 6, "box": 1}, {}, p6, st(party=PARTY5, map_=(0, 57)),
              [{"id": "e61", "type": "pc_deposit", "data": {"personality": 900, "species": 10, "box": 1, "why": "manual"}}], s)
    assert not s.of("gift") and not s.of("death") and not s.of("run_end")
    assert 900 in led.boxed and dict(led.areas_used) == areas and not led.dead and led.families_caught == fams
    eng.pc_reader = lambda: _pc(mon(900, 10, nick="Argo"))
    for tool in ("pc_withdraw", "unbench"):
        assert eng.check(tool, {"box": 1, "box_slot": 1}, st(party=PARTY5)).startswith("rule_blocked: exempt_catch")
    # a re-fold of the file's events keeps everything
    refold = RunLedger.from_events({"id": f"x{i}", "type": t, "data": d} for i, (t, d, *_) in enumerate(s.calls))
    assert refold.exempt == {900} and 10 not in refold.families_caught and refold.areas_used.keys() == areas.keys()


def test_running_from_an_exempt_encounter_spends_nothing_and_a_faint_there_is_a_death(env):
    _pacifidlog(env)
    eng, s = make_engine(env, encounters={"exempt_maps": {"0.57": "Scuba Safari"}}), Sink()
    _own(eng, PARTY5)
    r = wild(eng, s, species=10, map_=(0, 57), pers=900, party=PARTY5)      # Pacifidlog UNUSED
    assert r["verdict"] == "exempt"
    r = end(eng, s, "ran", map_=(0, 57), party=PARTY5)
    assert s.of("encounter_end")[-1][1]["outcome"] == "ran" and "note" not in r and not eng.ledger.areas_used
    wild(eng, s, species=30, map_=(0, 56), pers=901, party=PARTY5)
    assert s.of("encounter")[-1][1]["verdict"] == "counts"           # Pacifidlog is still its one chance
    end(eng, s, "won", map_=(0, 56), party=PARTY5)
    wild(eng, s, species=10, map_=(0, 57), pers=902, party=PARTY5)
    hurt = [mon(1, 1, hp=0), *PARTY5[1:]]
    eng.after("battle_turn", {}, {}, st("battle", (0, 57), PARTY5, [mon(902, 10)]), st("battle", (0, 57), hurt, [mon(902, 10)]),
              [{"id": "e70", "type": "faint", "data": {"personality": 1}}], s)
    eng.after("battle_turn", {}, {}, st("battle", (0, 57), hurt, [mon(902, 10)]), st("battle", (0, 57), hurt, [mon(902, 10)]), [], s)
    assert [c[1]["personality"] for c in s.of("death")] == [1] and not s.of("run_end")


@pytest.mark.parametrize("key,ids,expect", [("0.57", ["0.57"], True), ("0.5", ["0.57"], False), ("0.57", ["0.5"], False),
                                            ("10.1", ["10.1"], True), ("1.10", ["1.10"], True), ("1.1", ["1.10"], False)])
def test_map_id_matching_is_exact(env, key, ids, expect):
    eng, s = make_engine(env, encounters={"exempt_maps": {k: "x" for k in ids}}), Sink()
    g, n = (int(x) for x in key.split("."))
    wild(eng, s, map_=(g, n))
    assert (s.of("encounter")[-1][1]["verdict"] == "exempt") is expect


def test_shiny_on_an_exempt_map_is_a_normal_shiny_catch(env):
    eng, s = make_engine(env, **EXEMPT), Sink()
    _own(eng)
    wild(eng, s, species=10, map_=(1, 1), pers=900, shiny=True, party=FULL[:5])
    enc = s.of("encounter")[-1][1]
    assert enc["verdict"] == "shiny" and "exempt" not in enc
    end(eng, s, "caught", map_=(1, 1), party=FULL[:5], after_party=FULL[:5] + [mon(900, 10, nick="Glint")])
    assert 900 not in eng.ledger.exempt and 900 not in eng.ledger.unusable


def test_an_unread_personality_exempt_catch_is_still_exempt_after_the_party_shows_it(env):
    eng, s = make_engine(env, **EXEMPT), Sink()
    _own(eng, FULL[:5])
    enemy = [NS(personality=None, species=10, level=3, hp=10, max_hp=10, nickname="", shiny=False, is_egg=False)]
    ev = {"id": "e9", "type": "battle_start", "data": {"kind": "wild", "opponent": [], "party": []}}
    eng.after("walk_to", {}, {}, st(party=FULL[:5], map_=(1, 1)), st("battle", (1, 1), FULL[:5], enemy), [ev], s)
    assert s.of("encounter")[-1][1]["verdict"] == "exempt"
    end(eng, s, "caught", map_=(1, 1), party=FULL[:5], after_party=FULL[:5] + [mon(900, 10, level=3, nick="Argo")])
    pty = FULL[:5] + [mon(900, 10, level=3, nick="Argo")]
    eng.after("walk_to", {}, {}, st(party=pty), st(party=pty), [], s)      # the next call finds who it was
    assert [c[1]["note"] for c in s.of("rule_note")] == ["catch_seen_in_party"]
    assert 900 in eng.ledger.exempt and 10 not in eng.ledger.families_caught and not s.of("gift")
    refold = RunLedger.from_events({"id": f"x{i}", "type": t, "data": d} for i, (t, d, *_) in enumerate(s.calls))
    assert 900 in refold.exempt and 10 not in refold.families_caught


def test_an_exempt_mon_that_evolves_or_levels_stays_exempt(env):
    eng, s = make_engine(env, **EXEMPT), Sink()
    _own(eng, FULL[:5])
    wild(eng, s, species=1, map_=(1, 1), pers=900, party=FULL[:5])
    end(eng, s, "caught", map_=(1, 1), party=FULL[:5], after_party=FULL[:5] + [mon(900, 1, nick="Argo")])
    grown = FULL[:5] + [mon(900, 2, level=16, nick="Argo")]
    eng.after("walk_to", {}, {}, st(party=FULL[:5] + [mon(900, 1, nick="Argo")]), st(party=grown), [], s)
    assert eng._unusable(mon(900, 2, level=16)).startswith("rule_blocked: exempt_catch") and not s.of("gift")


def test_odd_exempt_ids_fail_loud_and_null_or_blank_load(env):
    for bad in ({"0.57": "a", "x": "b"}, ["0.57"], {"057": "a"}):
        with pytest.raises(ValueError):
            make_engine(env, encounters={"exempt_maps": bad})
    assert make_engine(env, encounters={"exempt_maps": None}).rules.exempt_maps == {}
    assert make_engine(env, encounters={"exempt_maps": {"0.57": ""}}).rules.exempt_maps == {"0.57": "exempt map"}




def _exempt_here(env, *, used):
    _pacifidlog(env)
    eng, s = make_engine(env, encounters={"exempt_maps": {"0.57": "Scuba Safari"}}), Sink()
    eng.bag_reader = lambda: NO_BALLS | {"Poké Balls": []}      # no balls: find_encounter would warn encounter_at_risk
    _own(eng, PARTY5)
    if used:
        wild(eng, s, map_=(0, 56), party=PARTY5)
        end(eng, s, "won", map_=(0, 56), party=PARTY5)
    return eng, st(map_=(0, 57), party=PARTY5)


def test_walk_note_on_an_exempt_map_does_not_call_it_the_areas_one_chance(env):
    eng, here = _exempt_here(env, used=False)
    eng.bag_reader = lambda: MASTER
    note = eng.walk_encounter(here)
    assert note is None or "one chance" not in note, note


def test_find_encounter_on_an_exempt_map_does_not_warn_about_the_areas_one_encounter(env):
    eng, here = _exempt_here(env, used=False)
    msg = eng.check("find_encounter", {"method": "land"}, here)
    assert msg is None or "one encounter" not in msg, msg


def test_find_encounter_on_an_exempt_map_of_a_used_area_is_not_called_uncatchable(env):
    eng, here = _exempt_here(env, used=True)
    msg = eng.check("find_encounter", {"method": "land"}, here)
    assert msg is None or "cannot be caught" not in msg, msg


def test_unusable_warnings_name_an_exempt_catch_whatever_the_gift_rule(env):
    from pipeline.nuzlocke.lookups import unusable_warnings
    for gifts in (True, False):
        eng = make_engine(env, encounters={"static_and_gift_count": gifts})
        eng.ledger.apply({"id": "e1", "type": "catch", "data": {"personality": 900, "species": 10, "exempt": "x"}})
        w = unusable_warnings(eng, eng.ledger, st(party=PARTY5 + [mon(900, 10, nick="Argo")]), eng.rules)
        assert len(w) == 1 and "exempt catch" in w[0] and w[0].startswith("Argo")


def test_exempt_maps_ids_with_leading_zeros_are_refused(env):
    for bad in ("0.057", "00.57", "01.1"):
        with pytest.raises(ValueError, match="leading zeros"):
            make_engine(env, encounters={"exempt_maps": {bad: "x"}})
    ok = {"0.0": "x", "10.57": "y"}
    assert make_engine(env, encounters={"exempt_maps": ok}).rules.exempt_maps == ok


def test_find_encounter_on_an_exempt_map_without_balls_says_nothing_can_be_caught(env):
    eng, here = _exempt_here(env, used=True)
    msg = eng.check("find_encounter", {"method": "land"}, here)
    assert msg.startswith("encounter_at_risk: this map is exempt (Scuba Safari") and "nothing can be caught" in msg
    assert eng.check("find_encounter", {"method": "land", "confirm": True}, here) is None


def test_a_battle_after_fish_is_the_rod_but_one_started_by_advance_dialog_is_unknown(env):
    """Live note 622: a bite answered by hand (press_buttons, advance_dialog) logged the encounter as method unknown."""
    eng, s = make_engine(env), Sink()
    wild(eng, s, tool="fish", args={"rod": "rod"}, map_=(0, 17))
    assert s.of("encounter")[0][1]["method"] == "rod"
    end(eng, s, "won", map_=(0, 17))
    wild(eng, s, tool="advance_dialog", args={}, map_=(0, 17))
    assert s.of("encounter")[1][1]["method"] == "unknown"


# -- a game with its own Nuzlocke mode boxes the fallen itself as the battle ends --------------------------------------
A, B, C = mon(100, 1, nick="Tide"), mon(200, 10, nick="Knot"), mon(300, 30, nick="Gull")
MADE_UP = mon(999, 30, level=1)             # the Lv. 1 Rattata the game creates when no box holds a living one


def _hp(m, hp):
    return NS(**{**vars(m), "hp": hp})


def _own_mode(env, *party, **rules):
    eng, s = make_engine(env, **rules), Sink()
    _own(eng, party or (A, B))
    eng.pc_reader = lambda: _pc()
    return eng, s


def _over(outcome):
    return {"id": "e000090", "type": "battle_end", "data": {"outcome": outcome}}


def _dead(s):
    return [c[1]["personality"] for c in s.of("death")]


def _walk(eng, s, party, before=None, tool="walk_to", events=()):
    """A call out of battle; returns its result."""
    return eng.after(tool, {}, {}, st(party=party if before is None else before), st(party=party), list(events), s)


TRAINER_START = {"id": "e000010", "type": "battle_start", "data": {"kind": "trainer", "trainer": "YOUNGSTER JOEY", "opponent": []}}


@pytest.mark.parametrize("same_call", [True, False])
def test_a_fallen_member_the_game_boxed_is_one_death_with_its_cause(env, same_call):
    eng, s = _own_mode(env)
    log = _logged(eng)
    log += [{"id": "e0", "type": "catch", "data": {"personality": m.personality, "species": m.species}} for m in (A, B)]
    eng.after("walk_to", {}, {}, st(party=[A, B]), st("battle", party=[A, B]), [TRAINER_START], s)
    faint = _faint(200, target={"species_id": 10}, battle_kind="trainer", trainer="YOUNGSTER JOEY",
                   hit={"side": "foe", "attacker": "Foe Rattata", "move": "Tackle", "source": "move"},
                   attacker={"personality": 8, "species": "Rattata", "species_id": 30})
    before, events = [A, B], [faint, _over("won")]
    if not same_call:
        before, events = [A, _hp(B, 0)], [_over("won")]
        eng.after("battle_turn", {}, {}, st("battle", party=[A, B]), st("battle", party=before), [faint], s)
    eng.pc_reader = lambda: _pc(_hp(B, 0))
    r = eng.after("battle_turn", {}, {}, st("battle", party=before), st(party=[A]), events, s)
    (d,) = [c[1] for c in s.of("death")]
    assert (d["personality"], d["nickname"], d["cause_event"]) == (200, "Knot", "e000077")
    assert (d["cause"]["opponent"], d["cause"]["move"], d["cause"]["trainer"]) == (30, "Tackle", "YOUNGSTER JOEY")
    assert any("Knot" in w and "nothing to bury" in w for w in r["warnings"])
    for _ in range(2):
        assert not any("nothing to bury" in w for w in _walk(eng, s, [A]).get("warnings") or [])
    assert _dead(s) == [200] and not {"whiteout", "run_end", "gift", "catch"} & set(s.types())
    _same_as_refold(eng, env, log)


@pytest.mark.parametrize("box", ["first", "last"])
def test_a_missed_faint_is_a_death_from_the_box_at_0_hp(env, box):
    eng, s = _own_mode(env)
    eng.after("walk_to", {}, {}, st(party=[A, B]), st("battle", party=[A, B]), [TRAINER_START], s)
    eng.pc_reader = lambda: _pc(_hp(B, 0)) if box == "first" else _pc(C, graveyard=[_hp(B, 0)])
    eng.after("battle_turn", {}, {}, st("battle", party=[A, B]), st(party=[A]), [_over("won")], s)
    _walk(eng, s, [A])
    (d,) = [c[1] for c in s.of("death")]
    assert d["personality"] == 200 and d["cause_event"] is None and d["unknown"] == ["cause_event"]
    assert d["cause"]["trainer"] == "YOUNGSTER JOEY" and set(d["cause"]["unknown"]) == {"opponent", "move"}


def test_a_field_poison_faint_the_game_boxed_names_no_battle(env):
    eng, s = _own_mode(env)
    eng.after("walk_to", {}, {}, st(party=[A, B]), st("battle", party=[A, B]), [TRAINER_START], s)
    eng.after("battle_turn", {}, {}, st("battle", party=[A, B]), st(party=[A, B]), [_over("won")], s)
    eng.pc_reader = lambda: _pc(_hp(B, 0))
    _walk(eng, s, [A], before=[A, _hp(B, 1)])
    _walk(eng, s, [A])
    (d,) = [c[1] for c in s.of("death")]
    assert d["personality"] == 200 and d["cause"]["battle"] is None and d["cause"]["trainer"] is None
    assert "battle" in d["cause"]["unknown"] and not s.of("whiteout")


BAD_BOX = {"bad_checksum": True}


@pytest.mark.parametrize("in_box", [
    [B],                                    # the player deposited it by hand, alive
    [_hp(B, 1)],                            # alive, badly hurt
    [_hp(B, None)],                         # its HP is unknown
    [],                                     # released
    [BAD_BOX, A],                           # its slot is unread
    [_hp(C, 0)],                            # another one, never ours, at 0 HP
    [NS(**{**vars(_hp(B, 0)), "is_egg": True})],
], ids=["alive", "hurt", "hp-unknown", "released", "slot-unread", "not-ours", "egg"])
@pytest.mark.parametrize("ended", [True, False])
def test_a_member_gone_from_the_party_with_no_0_hp_in_a_box_never_dies(env, in_box, ended):
    eng, s = _own_mode(env)
    eng.pc_reader = lambda: _pc(*in_box)
    before = st("battle", party=[A, B]) if ended else st(party=[A, B])
    eng.after("press_buttons", {}, {}, before, st(party=[A]), [_over("won")] if ended else [], s)
    _walk(eng, s, [A])
    assert not s.of("death") and not s.of("whiteout") and eng._is_dead(B) is False


@pytest.mark.parametrize("tool", ["pc_deposit", "bench"])
def test_a_living_deposit_or_a_borrowed_or_foreign_pokemon_at_0_hp_in_a_box_never_dies(env, tool):
    eng, s = _own_mode(env)
    eng.pc_reader = lambda: _pc(B)
    ev = {"id": "e50", "type": "pc_deposit", "data": {"personality": 200, "species": 10}}
    _walk(eng, s, [A], before=[A, B], tool=tool, events=[ev])
    _walk(eng, s, [A, B], before=[A], tool="pc_withdraw", events=[{**ev, "type": "pc_withdraw"}])
    eng.ledger.temporary.add(300)                       # lent by a script: never ours
    eng.pc_reader = lambda: _pc(_hp(C, 0), _hp(MADE_UP, 0))
    eng.after("battle_turn", {}, {}, st("battle", party=[A, B, C]), st(party=[A, B]), [_over("won")], s)
    assert not s.of("death")


def _raises():
    raise OSError("the PC is unread")


@pytest.mark.parametrize("pc", [None, _raises, lambda: None, lambda: _pc(BAD_BOX)], ids=["no-reader", "raises", "none", "slot"])
def test_a_failed_box_read_is_no_death_and_the_next_whole_read_is_one(env, pc):
    eng, s = _own_mode(env)
    eng.pc_reader = pc
    eng.after("battle_turn", {}, {}, st("battle", party=[A, B]), st(party=[A]), [_over("won")], s)
    assert not s.of("death")
    eng.pc_reader = lambda: _pc(_hp(B, 0))
    _walk(eng, s, [A])
    _walk(eng, s, [A])
    assert _dead(s) == [200]


def test_an_unread_party_decides_no_death_until_a_whole_read(env):
    eng, s = _own_mode(env)
    eng.pc_reader = lambda: _pc(_hp(B, 0))
    fought = st("battle", party=[A, B])
    eng.after("battle_turn", {}, {}, fought, None, [_over("won")], s)
    eng.after("walk_to", {}, {}, None, st(party=[A, BAD_BOX]), [], s)
    eng.after("walk_to", {}, {}, None, st("battle", party=[A]), [], s)      # in a battle the box is not judged
    assert not s.of("death") and not s.of("whiteout")
    eng.after("walk_to", {}, {}, None, st(party=[A]), [], s)
    assert _dead(s) == [200]


@pytest.mark.parametrize("read", [True, False])
@pytest.mark.parametrize("whiteout", ["run_ends", "continue_with_penalty"])
def test_the_pokemon_put_in_a_lost_party_is_neither_dead_nor_a_catch(env, whiteout, read):
    eng, s = _own_mode(env, whiteout=whiteout)
    eng.ledger.apply({"id": "e1", "type": "catch", "data": {"personality": 300, "species": 30, "in_party": False}})
    eng.pc_reader = lambda: _pc(_hp(A, 0), _hp(B, 0))
    faint = [_faint(200, target={"species_id": 10})] if read else []
    eng.after("battle_turn", {}, {}, st("battle", party=[_hp(A, 0), _hp(B, 3)]), st(party=[C]), faint + [_over("lost")], s)
    _walk(eng, s, [C])
    assert sorted(_dead(s)) == [100, 200] and len(s.of("whiteout")) == 1
    assert len(s.of("run_end")) == (whiteout == "run_ends") and not {"catch", "gift"} & set(s.types())
    assert eng._is_dead(C) is False


@pytest.mark.parametrize("read", [True, False])
def test_the_pokemon_the_game_makes_up_after_a_loss_is_neither_dead_nor_a_catch(env, read):
    eng, s = _own_mode(env)
    eng.pc_reader = lambda: _pc(_hp(A, 0), _hp(B, 0))
    faint = [_faint(200, target={"species_id": 10})] if read else []
    eng.after("battle_turn", {}, {}, st("battle", party=[_hp(A, 0), _hp(B, 3)]), st(party=[MADE_UP]), faint + [_over("lost")], s)
    _walk(eng, s, [MADE_UP])
    assert sorted(_dead(s)) == [100, 200] and not s.of("catch")
    assert len(s.of("whiteout")) == len(s.of("run_end")) == 1
    assert not [c for c in s.of("rule_note") if c[1]["note"] in ("temporary_party", "lost_with_temporary_party")]


@pytest.mark.parametrize("newcomer", [None, C, MADE_UP], ids=["empty", "boxed", "made-up"])
def test_a_whole_party_gone_through_poison_is_one_whiteout(env, newcomer):
    eng, s = _own_mode(env, A)
    eng.ledger.apply({"id": "e1", "type": "catch", "data": {"personality": 300, "species": 30, "in_party": False}})
    eng.pc_reader = lambda: _pc(_hp(A, 0))
    party = [] if newcomer is None else [newcomer]
    _walk(eng, s, party, before=[_hp(A, 1)])
    _walk(eng, s, party)
    assert _dead(s) == [100] and s.of("death")[0][1]["cause"]["battle"] is None
    assert len(s.of("whiteout")) == len(s.of("run_end")) == 1 and not s.of("catch")


def test_boxed_deaths_beside_a_living_member_are_no_whiteout(env):
    eng, s = _own_mode(env, A, B, C)
    eng.pc_reader = lambda: _pc(_hp(A, 0), _hp(B, 0))
    _walk(eng, s, [C], before=[_hp(A, 1), _hp(B, 1), C])
    assert sorted(_dead(s)) == [100, 200] and not s.of("whiteout") and not s.of("run_end")


def test_a_run_without_such_a_mode_keeps_its_dead_in_the_party_until_the_bury(env):
    eng, s = _own_mode(env)
    reads = []
    eng.pc_reader = lambda: reads.append(1) or _pc()
    down = [A, _hp(B, 0)]
    eng.after("battle_turn", {}, {}, st("battle", party=[A, B]), st(party=down),
              [_faint(200, target={"species_id": 10}), _over("won")], s)
    r = _walk(eng, s, down)
    assert _dead(s) == [200] and not reads              # nobody is missing: the boxes are not read for it
    assert not any("nothing to bury" in w for w in r.get("warnings") or [])
    eng.pc_reader = lambda: _pc(graveyard=[_hp(B, 0)])
    r = _walk(eng, s, [A], before=down, tool="bury", events=[
        {"id": "e60", "type": "pc_deposit", "data": {"personality": 200, "species": 10}}])
    _walk(eng, s, [A])
    assert _dead(s) == [200] and not s.of("whiteout") and not s.of("run_end")
    assert not any("nothing to bury" in w for w in r.get("warnings") or [])


def test_a_living_member_the_player_boxed_never_dies_from_a_0_hp_box_read(env):
    """A box's HP is computed and may read too low: only a battle's end, a walk or poison says the game boxed it."""
    hurt, caught = _hp(B, 3), mon(400, 30, nick="New")
    dep = {"id": "e50", "type": "pc_deposit", "data": {"personality": 200, "species": 10}}
    late = {"id": "e90", "type": "battle_end", "data": {"outcome": "won", "late": True}}
    for tool, events in (("pc_deposit", [dep]), ("bench", [dep]), ("press_buttons", []), ("press_buttons", [late])):
        eng, s = _own_mode(env)
        eng.pc_reader = lambda: _pc(_hp(B, 0))
        _walk(eng, s, [A], before=[A, hurt], tool=tool, events=events)
        _walk(eng, s, [A])
        eng.after("battle_turn", {}, {}, st("battle", party=[A]), st(party=[A]), [_over("won")], s)
        assert not s.of("death") and not s.of("whiteout"), tool
    six = [A, hurt, *(mon(500 + i, 1) for i in range(4))]      # a catch swapped into a full party boxes a living one
    eng, s = _own_mode(env, *six)
    eng.pc_reader = lambda: _pc(_hp(B, 0))
    party = [m for m in six if m is not hurt] + [caught]
    eng.after("catch", {}, {}, st("battle", party=six), st(party=party), [_over("caught")], s)
    _walk(eng, s, party)
    assert not s.of("death")
    poisoned = NS(**{**vars(hurt), "status": 1 << 3})          # poison does say so, whoever pressed the buttons
    eng, s = _own_mode(env)
    eng.pc_reader = lambda: _pc(_hp(B, 0))
    _walk(eng, s, [A], before=[A, poisoned], tool="press_buttons")
    assert _dead(s) == [200]


# -- a table of species 0 is no encounter; anything real or unknown still stops ----------------------------------------
def _tabs(**species):
    return {m: {"slots": [{"species": s, "min": 2, "max": 3} for s in sp]} for m, sp in species.items()}


def _risk_engine(env, by_map):
    ext, _ = env
    area = {"id": "route-101", "name": "Route 101", "maps": ["0.16", "0.18"]} | ({} if by_map is None else {"by_map": by_map})
    (ext / "areas.json").write_text(json.dumps({"areas": [area]}))
    eng = make_engine(env)
    eng.bag_reader = lambda: BALLS
    return eng


HURT, WELL = [_hurt(1, 3), mon(2, 30)], [mon(1, 10), mon(2, 30)]


def test_a_land_table_of_species_0_stops_no_walk_and_notes_nothing_but_water_and_rods_still_stop(env):
    eng = _risk_engine(env, {"0.16": _tabs(land=[0, 0], water=[7], old_rod=[0, 7]), "0.18": _tabs(land=[10])})
    assert eng.check("find_encounter", {"method": "land"}, st(party=HURT)) is None
    assert eng.walk_encounter(st(party=HURT)) is None and eng.walk_encounter(st(party=WELL)) is None
    assert eng.walk_encounter(st(party=HURT), method="water").startswith("encounter_at_risk")
    assert "still unused" in eng.walk_encounter(st(party=WELL), method="water")
    for tool, args in (("find_encounter", {"method": "water"}), ("find_encounter", {"method": "old_rod"}),
                       ("fish", {"rod": "rod"}), ("fish", {"rod": "Old Rod"})):
        assert eng.check(tool, args, st(party=HURT)).startswith("encounter_at_risk"), (tool, args)
    assert eng.walk_encounter(st(map_=(0, 18), party=HURT)).startswith("encounter_at_risk")    # the area's other map


@pytest.mark.parametrize("by_map", [None, {"0.16": _tabs(land=[10])}, {"0.16": _tabs(land=[0, 0, 10])}],
                         ids=["no_by_map", "real", "one_real_slot"])
def test_a_real_or_unknown_land_table_still_stops(env, by_map):
    eng = _risk_engine(env, by_map)
    assert eng.check("find_encounter", {}, st(party=HURT)).startswith("encounter_at_risk")
    assert eng.walk_encounter(st(party=HURT)).startswith("encounter_at_risk")
    assert "still unused" in eng.walk_encounter(st(party=WELL))


@pytest.mark.parametrize("areas", [None, "", "{}", '{"areas": []}', '{"areas": null}'])
def test_with_no_areas_data_the_risk_stop_stays(env, areas):
    ext, _ = env
    (ext / "areas.json").unlink() if areas is None else (ext / "areas.json").write_text(areas)
    eng = make_engine(env)
    assert eng.check("find_encounter", {}, st(party=HURT)).startswith("encounter_at_risk")
    assert eng.walk_encounter(st(party=HURT)).startswith("encounter_at_risk")


@pytest.mark.parametrize("rod", ["best", "any", "super", "good", "old", "old-rod", "Old Rod", "rod"])
def test_every_rod_name_the_fish_tool_takes_still_stops(env, rod):
    from pipeline.exec.fishing import rod_key
    assert rod_key(rod)                                     # the fish tool casts with it
    eng = _risk_engine(env, {"0.16": _tabs(old_rod=[7], super_rod=[7])})
    assert (eng.check("fish", {"rod": rod}, st(party=HURT)) or "").startswith("encounter_at_risk")


def test_a_method_it_does_not_know_is_not_no_table(env):
    eng = _risk_engine(env, {"0.16": _tabs(land=[7])})
    assert eng._no_table([0, 16], "water") and not eng._no_table([0, 16], "unknown")
    assert eng.check("find_encounter", {"method": "x"}, st(party=HURT)).startswith("encounter_at_risk")
    assert eng._grind_unused([0, 16], "x").startswith("rule_blocked")


@pytest.mark.parametrize("rom_id", ["seaglass-3.0-b9f4d332", "emerald-us-f3ae0881", "pokemon-hns-79ee6df0"])
def test_every_map_with_a_real_table_of_a_rom_still_stops(tmp_path, rom_id):
    from pipeline.paths import rom_dir
    ext = rom_dir(rom_id) / "extracted"
    if not (ext / "encounters.json").exists() or not (ext / "areas.json").exists():
        pytest.skip("extracted json not present")
    eng = RulesEngine(tmp_path, load_rules(tmp_path), ext)
    real = [(k, m) for k, r in json.loads((ext / "encounters.json").read_text()).items()
            for m, t in r["methods"].items() if m != "hidden" and any(s["species"] for s in t["slots"])]
    assert real
    for k, m in real:
        why = eng.check("find_encounter", {"method": m}, st(map_=tuple(map(int, k.split("."))), party=HURT))
        assert why and why.startswith("encounter_at_risk"), (k, m)


@pytest.mark.parametrize("order", ["team", "menu"])
def test_a_fainted_partner_mon_is_refused_as_the_partners_in_either_order(env, order):
    """The partner's own faint is no death of ours; even one the ledger called dead is refused as the partner's."""
    eng, _ = _partner_engine(env)
    s = _p("partner", party=_battle_party(hp={3: 0}, partner_hp={7: 0}))
    if order == "menu":
        s.party, s.party_order = [s.party[i] for i in (0, 3, 1, 2, 4, 5)], "menu"
    eng.ledger.apply({"id": "d1", "type": "death", "data": {"personality": 3}})
    eng.ledger.dead[7] = "x1"
    slot = {m.personality: i for i, m in enumerate(s.party)}
    for form in (lambda o: {"action": o}, lambda o: {"action": {"orders": [{"pos": "left", **o}]}}):
        for o in (lambda i: {"switch": i}, lambda i: {"item": "Potion", "target": i}):
            for p in PARTNER:
                why = eng.check("battle_turn", form(o(slot[p])), s)
                assert why.startswith("rule_blocked") and "partner's" in why and "dead" not in why, (p, why)
            why = eng.check("battle_turn", form(o(slot[3])), s)
            assert "dead" in why and "partner" not in why, why        # our own dead one
            assert "partner" not in (eng.check("battle_turn", form(o(slot[1])), s) or "")
    eng._partner_keys.clear()                                     # as after a restart: only this read tells
    assert [m.personality for m in eng._ours(s)] == [2, 1, 3]
    eng.after("battle_turn", {}, {}, s, s, [], sink := Sink())
    assert not sink.of("gift") and not set(PARTNER) & set(eng.ledger.party_mons)
    s.party[slot[7]] = {"bad_checksum": True}
    assert eng.check("battle_turn", {"action": {"switch": slot[7]}}, s).startswith("rule_check_failed")


@pytest.mark.parametrize("level, said", [(15, "Alive is at the level cap (15)"), (14, "Alive is within one level of the cap (15)")])
def test_cap_warnings_leave_out_the_dead(env, level, said):
    eng, s = make_engine(env), Sink()
    party = [mon(1, 1, level=level, nick="Alive"), mon(2, 10, level=level, nick="Fallen", hp=0),
             mon(3, 10, level=level, nick="Revived")]
    eng.ledger.dead[3] = {}                             # dead by the rules, healed by a nurse
    r = eng.after("battle_turn", {}, {}, st("battle", party=party), st("battle", party=party), [], s)
    (w,) = [w for w in r["warnings"] if "cap (15)" in w]
    assert w.startswith(said) and "Fallen" not in w and "Revived" not in w, r["warnings"]


# -- shiny gifts (the shiny clause covers gifts) ---------------------------------------------------------------
SHINY_WHY = "shiny clause: always usable, does not use the area"


def _gift_on_route(eng, s, gift, party=FULL[:4]):
    """`party` is owned already; `gift` joins it in the field on Route 101."""
    _own(eng, party)
    eng.after("interact", {}, {}, st(party=party), st(party=[*party, gift]), [], s)
    return s.of("gift")[-1][1]


@pytest.mark.parametrize("used", [False, True])
def test_a_shiny_gift_uses_no_area_and_is_usable(env, used):
    eng, s = make_engine(env), Sink()
    if used:
        _used_area(eng, s, FULL[:4])
    before = dict(eng.ledger.areas_used)
    g = _gift_on_route(eng, s, mon(77, 30, shiny=True))
    assert (g["counts"], g["why"]) == (False, SHINY_WHY) and "usable" not in g
    assert eng.ledger.areas_used == before and not eng.ledger.unusable and 30 in eng.ledger.families_caught
    assert [c[1]["note"] for c in s.of("rule_note") if c[1]["note"] == "unusable_in_party"] == []
    party = [*FULL[:4], mon(77, 30, shiny=True)]
    assert eng.check("choose_party", {"slots": [5, 1, 2]}, st(party=party)) is None
    if not used:                                # the area's real encounter is still there to be had
        wild(eng, s, species=10, party=party)
        assert s.of("encounter")[0][1]["verdict"] == "counts"


def test_a_shiny_gift_with_the_clause_off_is_judged_like_any_other(env):
    eng, s = make_engine(env, encounters={"shiny_clause": False}), Sink()
    _used_area(eng, s, FULL[:4])
    g = _gift_on_route(eng, s, mon(77, 30, shiny=True))
    assert g["why"] == "area already used" and g["usable"] is False and eng.ledger.unusable == {77}


def test_a_shiny_egg_uses_no_area(env):
    eng, s = make_engine(env), Sink()
    egg = mon(77, 30, level=1, shiny=True)
    egg.is_egg = True
    g = _gift_on_route(eng, s, egg)
    assert (g["counts"], g["why"], g["egg"]) == (False, SHINY_WHY, True) and not eng.ledger.areas_used


def test_a_shiny_starter_is_still_the_starter(env):
    eng, s = make_engine(env), Sink()
    eng.after("interact", {}, {}, st(), st(party=[mon(1, 1, shiny=True)]), [], s)
    assert s.of("gift")[0][1]["why"] == "starter" and eng.ledger.starter == 1


@pytest.mark.parametrize("shiny", [True, False])
def test_a_shiny_gift_sent_to_the_pc_on_a_used_area_is_usable(env, shiny):
    eng, s = make_engine(env), Sink()
    _used_area(eng, s)
    eng.pc_reader = lambda: _pc(mon(77, 351, nick="Doldrums", shiny=shiny))
    _box_gift(eng, s)
    g = [c[1] for c in s.of("gift") if c[1]["personality"] == 77][0]
    assert g["why"] == (SHINY_WHY if shiny else "area already used")
    assert eng.ledger.unusable == (set() if shiny else {77}) and 77 in eng.ledger.boxed
    assert (eng.check("pc_withdraw", {"box": 1, "box_slot": 1}, st(party=FULL[:5])) is None) is shiny


def _old_gifts(shiny):
    """The log as written before the change: a shiny judged like any gift (it used an area, or was never to be fielded)."""
    rows = [{"personality": 7, "species": 10, "area_key": "route-101", "counts": True,
             "why": "gift uses the area's encounter", "shiny": shiny},
            {"personality": 8, "species": 30, "area_key": "route-102", "counts": False, "why": "area already used",
             "usable": False, "shiny": shiny}]
    return [{"id": f"e{i:06d}", "type": "gift", "data": d} for i, d in enumerate(rows, 1)]


@pytest.mark.parametrize("shiny, clause, used, unusable", [
    (True, True, [], set()), (True, False, ["route-101"], {8}),
    (False, True, ["route-101"], {8}), (None, True, ["route-101"], {8})])      # None: the log could not read it
def test_an_old_log_refolds_a_shiny_gift_by_the_clause(env, shiny, clause, used, unusable):
    (env[1] / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in _old_gifts(shiny)))
    led = make_engine(env, encounters={"shiny_clause": clause}).ledger          # the engine hands the run's rule to the fold
    assert list(led.areas_used) == used and led.unusable == unusable
    assert led.families_caught == {10, 30} and {7, 8} <= set(led.party_mons)
