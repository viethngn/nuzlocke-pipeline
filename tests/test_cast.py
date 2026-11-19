import json
from types import SimpleNamespace as NS

from pipeline.run.cast import build_cast, write_cast
from tests.test_run_recorder import Client, events, make, mon, st

SPR = {"pokemon": {"1": {"front": ["p/f0.png", "p/f1.png"], "back": "p/b.png", "shiny_front": ["p/s0.png"],
                         "icon": ["i/0.png"], "name": "Bulbasaur"}}}


def ev(i, type, data, **kw):
    return {"id": f"e{i:06d}", "type": type, "data": data, "map_name": "Route 101", **kw}


def test_cast_fold():
    log = [ev(1, "catch", {"species": 1, "personality": 255, "nickname": None, "level": 5}),
           ev(2, "nickname", {"personality": 255, "name": "Bulby", "species": 1}),
           ev(3, "ko", {"personality": 9, "attacker": {"personality": 255}, "target": {"personality": 9}}),
           ev(4, "level_up", {"personality": 255, "level": 6}),
           ev(5, "pc_deposit", {"personality": 255}),
           ev(6, "death", {"personality": 255, "cause": "x"})]
    c = build_cast(log, SPR)
    assert list(c["members"]) == ["000000ff"]
    m = c["members"]["000000ff"]
    assert m["status"] == "dead" and m["kos"] == 1 and m["nickname"] == "Bulby" and m["level"] == 6
    assert [x["kind"] for x in m["moments"]] == ["catch", "ko", "death"]
    assert m["sprites"]["front"] == "p/f0.png" and m["met"]["event"] == "e000001" and m["nature"]


def test_cast_follows_evolution():
    log = [ev(1, "catch", {"species": 1, "personality": 1, "level": 5}),
           ev(2, "evolution", {"decision": "cancel", "from": 1, "to": 2, "personality": 1}),
           ev(3, "evolution", {"decision": "allow", "from": "Bulbasaur", "to": "Ivysaur", "to_species": 2, "personality": 1}),
           ev(4, "faint", {"personality": 1}), ev(5, "battle_start", {"kind": "wild", "party": [{"personality": 1, "hp": 5}]})]
    m = build_cast(log, None)["members"]["00000001"]
    assert m["species"] == 2 and [h["species"] for h in m["species_history"]] == [1, 2]
    assert [x["kind"] for x in m["moments"]] == ["catch", "evolution", "faint", "first_battle"]
    assert build_cast(log, SPR)["members"]["00000001"]["sprites"]["front"] is None  # id 2 not in the fake manifest


def test_cast_shedinja_copy_gets_its_own_member():
    log = [ev(1, "gift", {"species": 20, "personality": 7, "nickname": "Bug", "level": 5}),
           ev(2, "evolution", {"decision": "allow", "from": "Nincada", "to": "Ninjask", "to_species": 22, "personality": 7}),
           ev(3, "gift", {"species": 21, "personality": 7, "nickname": "SHEDINJA", "level": 20}),
           ev(4, "nickname", {"personality": 7, "name": "Husk", "species": 21}),
           ev(5, "death", {"personality": 7, "species": 21, "cause": "x"})]
    mem = build_cast(log, None, shed=frozenset({21}))["members"]
    assert len(mem) == 2
    nin, shed = mem["00000007"], next(v for k, v in mem.items() if k != "00000007")
    assert nin["species"] == 22 and nin["nickname"] == "Bug" and nin["status"] == "party"
    assert shed["species"] == 21 and shed["nickname"] == "Husk" and shed["status"] == "dead"
    assert shed["nature"] == nin["nature"]


def test_cast_shedinja_faint_and_ko_key_by_species_id():
    log = [ev(1, "gift", {"species": 22, "personality": 7, "level": 20}),
           ev(2, "gift", {"species": 21, "personality": 7, "level": 20}),
           ev(3, "ko", {"personality": 9, "attacker": {"personality": 7, "species": "Shedinja", "species_id": 21},
                        "target": {"personality": 9}}),
           ev(4, "faint", {"personality": 7, "target": {"personality": 7, "species_id": 21}}),
           ev(5, "death", {"personality": 7, "species": 21, "cause": "x"})]
    mem = build_cast(log, None, shed=frozenset({21}))["members"]
    nin, shed = mem["00000007"], next(v for k, v in mem.items() if k != "00000007")
    assert [x["kind"] for x in nin["moments"]] == ["gift"] and nin["kos"] == 0 and nin["status"] == "party"
    assert [x["kind"] for x in shed["moments"]] == ["gift", "ko", "faint", "death"] and shed["kos"] == 1
    # an old-style faint/ko with no species_id still folds to the personality's first member
    old = build_cast(log[:2] + [ev(6, "faint", {"personality": 7, "target": {"personality": 7}}),
                                ev(7, "ko", {"attacker": {"personality": 7}, "target": {}})],
                     None, shed=frozenset({21}))["members"]["00000007"]
    assert [x["kind"] for x in old["moments"]] == ["gift", "faint", "ko"]


def test_write_cast_atomic(tmp_path):
    p = write_cast(tmp_path, [ev(1, "catch", {"species": 1, "personality": 1})], None)
    assert json.loads(p.read_text())["members"] and p.name == "cast.json"


def test_first_visit_shot_only_once(tmp_path):
    rec, d = make(tmp_path, [st(), st(map_=(0, 16)), st(map_=(0, 16)), st(map_=(0, 9)), st(map_=(0, 9)),
                             st(map_=(0, 16)), st(map_=(0, 16))])
    for _ in range(3):
        rec.around("walk_to", {}, lambda: {"status": "done"})
    mes = [e for e in events(d) if e["type"] == "map_enter" and e["data"]["to"] == [0, 16]]
    assert len(mes) == 2 and "shot" in mes[0] and "shot" not in mes[1]


def test_shot_failure_keeps_event(tmp_path):
    rec, d = make(tmp_path, [st(), st(map_=(0, 16))])

    def boom(path):
        raise OSError("bridge down")

    rec.client.screenshot = boom
    out = rec.around("walk_to", {}, lambda: {"status": "done"})
    me = next(e for e in events(d) if e["type"] == "map_enter")
    assert me["shot"] is None and "bridge down" in me["shot_error"] and "record_error" not in out


def test_screenshot_tool_event(tmp_path):
    rec, d = make(tmp_path, [st()])
    out = rec.screenshot("the gym door")
    e = next(e for e in events(d) if e["type"] == "screenshot")
    assert out["status"] == "done" and e["data"] == {"note": "the gym door"} and (d / e["shot"]).exists()
    assert make(tmp_path / "x", [st()], run=False)[0].screenshot("")["reason"] == "no_run"


def test_nickname_gets_shot_and_cast_written(tmp_path):
    rec, d = make(tmp_path, [st(), st()])
    rec.around("nickname", {}, lambda: {"status": "done", "nickname_event": {
        "type": "nickname", "personality": 1, "name": "Bob", "species": 280}})
    assert next(e for e in events(d) if e["type"] == "nickname")["shot"]
    assert (d / "cast.json").exists()


def test_personality_on_events(tmp_path):
    party = [mon(7, species=280), mon(8, species=281)]
    rec, d = make(tmp_path, [st(party=party), st(party=party)])
    rec.around("battle_turn", {"action": {"advance": True}}, lambda: {
        "status": "done", "new_events": [{"type": "level_up", "mon": "N8", "level": 6},
                                          {"type": "move_learned", "mon": "Nobody", "learned": "Tackle"}]})
    lu = next(e for e in events(d) if e["type"] == "level_up")
    ml = next(e for e in events(d) if e["type"] == "move_learned")
    assert lu["data"]["personality"] == 8
    assert ml["data"]["personality"] is None and ml["data"]["unknown"] == ["personality"]


def test_catch_carries_gender_shiny_and_unknown(tmp_path):
    p = mon(7)
    p.shiny = True
    rec, d = make(tmp_path, [st(party=[p]), st(party=[p])])
    rec.tables = NS(species=lambda i: NS(name="S", gender_ratio=0), move=lambda i: NS(name="Tackle"))
    rec.emit("catch", {"species": 280, "personality": 7, "level": 5}, state=st(party=[p]))
    rec.emit("catch", {"species": 280, "personality": 99, "level": 5}, state=st(party=[p]))
    a, b = [e["data"] for e in events(d) if e["type"] == "catch"]
    assert a["gender"] == "M" and a["shiny"] is True and a["moves"] == ["Tackle"]
    assert b["gender"] is None and b["unknown"] == ["gender", "shiny"]


def test_cast_nature_is_the_effective_one(tmp_path):
    p = mon(255)
    p.nature = 15                                      # decoded (Mint-aware) nature; 255 % 25 = 5 (Bold)
    rec, d = make(tmp_path, [st(party=[p]), st(party=[p])])
    rec.tables = NS(species=lambda i: NS(name="S", gender_ratio=0), move=lambda i: NS(name="Tackle"))
    rec.emit("gift", {"species": 1, "personality": 255, "level": 5}, state=st(party=[p]))
    gift = next(e for e in events(d) if e["type"] == "gift")
    assert gift["data"]["nature"] == "Modest"
    assert build_cast([gift], None)["members"]["000000ff"]["nature"] == "Modest"
    assert build_cast([ev(1, "gift", {"species": 1, "personality": 255})], None)["members"]["000000ff"]["nature"] == "Bold"
    m = build_cast([ev(1, "gift", {"species": 1, "personality": 255, "gender": "F", "shiny": True})], None)["members"]["000000ff"]
    assert m["gender"] == "F" and m["shiny"] is True   # the member keeps gender and shiny beside the nature


def test_first_battle_only_for_mons_that_appeared():
    log = [ev(1, "catch", {"species": 1, "personality": 1}), ev(2, "catch", {"species": 1, "personality": 2}),
           ev(3, "catch", {"species": 1, "personality": 3}),
           ev(4, "battle_start", {"party": [{"personality": 1, "hp": 5}, {"personality": 2, "hp": 5}, {"personality": 3, "hp": 5}]}),
           ev(5, "turn", {"active": 2})]
    ms = build_cast(log, None)["members"]
    first = {k: [x["kind"] for x in v["moments"] if x["kind"] == "first_battle"] for k, v in ms.items()}
    assert first == {"00000001": ["first_battle"], "00000002": ["first_battle"], "00000003": []}


def test_cast_first_battle_for_both_actives():
    log = [ev(i, "catch", {"species": 1, "personality": i}) for i in (1, 2, 3)] + [
        ev(4, "turn", {"active": 2, "actives": {"left": 2, "right": 3}})]
    ms = build_cast(log, None)["members"]
    first = {k: [x["kind"] for x in v["moments"] if x["kind"] == "first_battle"] for k, v in ms.items()}
    assert first == {"00000001": [], "00000002": ["first_battle"], "00000003": ["first_battle"]}


def test_branching_evolution_reads_species_from_party(tmp_path):
    p = mon(7, species=2)
    rec, d = make(tmp_path, [st(party=[p]), st(party=[p])])
    rec.around("battle_turn", {"action": {"evolution": "allow"}}, lambda: {
        "status": "done", "new_events": [{"type": "evolution", "decision": "allow", "from": "A", "to": None,
                                           "to_species": None, "personality": 7}]})
    assert next(e for e in events(d) if e["type"] == "evolution")["data"]["to_species"] == 2


def test_cast_moves_are_names_and_fold_tm_taught():
    names = {57: "Surf", 33: "Tackle", 91: "Dig"}
    log = [ev(1, "catch", {"species": 1, "personality": 1, "moves": ["Tackle", "Growl"]}),
           ev(2, "move_learned", {"personality": 1, "move": 57, "forgot": 33}),
           ev(3, "tm_taught", {"personality": 1, "move": 91}),
           ev(4, "move_learned", {"personality": 1, "learned": "Water Gun", "forgot": "Growl"}),
           ev(5, "tm_taught", {"personality": 1, "move": 999})]
    m = build_cast(log, None, move_name=lambda i: names[i])["members"]["00000001"]
    assert m["moves"] == ["Surf", "Dig", "Water Gun", "999"] and "moves" in m["unknown"]
    assert "moves" not in build_cast(log[:4], None, move_name=lambda i: names[i])["members"]["00000001"]["unknown"]


def test_nickname_before_catch_keeps_the_name():
    """tides-03 e000290/e000293: the nickname event came before the catch, whose nickname was None."""
    from pipeline.nuzlocke.ledger import RunLedger
    log = [ev(1, "nickname", {"personality": 7, "name": "Knot", "species": 263}),
           ev(2, "catch", {"species": 263, "personality": 7, "nickname": None, "level": 2})]
    m = build_cast(log, None)["members"]["00000007"]
    assert m["nickname"] == "Knot" and m["moments"][0]["line"] == "Caught Knot at level 2"
    led = RunLedger.from_events(log)
    assert led.party_mons[7]["nickname"] == "Knot" and "Knot" in led.nicknames
    # the normal order, and a later rename still wins
    log = [log[1], log[0], ev(3, "nickname", {"personality": 7, "name": "Rope", "species": 263})]
    assert build_cast(log, None)["members"]["00000007"]["nickname"] == "Rope"
    assert RunLedger.from_events(log).party_mons[7]["nickname"] == "Rope"
    # a Shedinja copy shares the personality: Ninjask's name does not land on it
    shed = frozenset({292})
    log = [ev(1, "nickname", {"personality": 7, "name": "Buzz", "species": 291}),
           ev(2, "catch", {"species": 291, "personality": 7, "nickname": None, "level": 20}),
           ev(3, "gift", {"species": 292, "personality": 7, "nickname": None, "level": 20})]
    c = build_cast(log, None, shed=shed)["members"]
    assert c["00000007"]["nickname"] == "Buzz" and c[f"{7 | 1 << 32:08x}"]["nickname"] is None
    led = RunLedger.from_events(log, shed=shed)
    assert led.party_mons[7]["nickname"] == "Buzz" and led.party_mons[7 | 1 << 32]["nickname"] is None


def test_tides04_buoybell_nickname_two_calls_before_its_nameless_catch():
    """tides-04 as logged: the nickname event (e000976), then a late battle_end, a heal and the catch (e000985,
    nickname null, written inside the Rustboro Pokémon Center). The cast and the ledger still name it Buoybell."""
    from pipeline.nuzlocke.ledger import RunLedger
    rb = {"map_name": "Rustboro City"}
    log = [ev(929, "encounter", {"area_key": "rustboro-city", "species": 433, "family": 433, "level": 6,
                                 "personality": 801844756, "verdict": "counts", "uses_area": True}, **rb),
           ev(976, "nickname", {"personality": 801844756, "name": "Buoybell", "species": 433, "where": "party",
                                "party_slot": 5}, **rb),
           ev(977, "party_change", {"added": [{"personality": 801844756, "species": 433, "nickname": "Buoybell",
                                               "level": 6}], "removed": [], "reordered": False}, **rb),
           ev(981, "battle_end", {"outcome": "caught", "late": True, "reason": "caught"}, **rb),
           ev(983, "heal", {"where": "pokemon_center"}, **rb),
           ev(984, "encounter_end", {"encounter": "e000929", "outcome": "caught"}, **rb),
           ev(985, "catch", {"encounter": "e000929", "species": 433, "family": 433, "personality": 801844756,
                             "nickname": None, "level": 6, "in_party": True, "shiny": False, "nature": "Docile",
                             "gender": "F", "moves": ["Wrap", "Growl"]}, **rb)]
    m = build_cast(log, None)["members"][f"{801844756:08x}"]
    assert m["nickname"] == "Buoybell" and m["met"]["area"] == "Rustboro City" and m["status"] == "party"
    assert m["moments"][0]["line"] == "Caught Buoybell at level 6"
    led = RunLedger.from_events(log)
    got = led.party_mons[801844756]
    assert got["nickname"] == "Buoybell" and got["via"] == "catch" and got["area_key"] == "rustboro-city"
    assert "Buoybell" in led.nicknames
