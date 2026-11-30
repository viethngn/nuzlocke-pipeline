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
    assert b["gender"] == "M" and b["shiny"] is None and b["unknown"] == ["shiny"]   # in the PC: gender from personality



def _pc_look(tmp_path, type, data, ratio, party=None):
    """One catch/gift logged with `party` (default: nobody matching, so it went to the PC); its logged data."""
    party = [mon(7)] if party is None else party
    rec, d = make(tmp_path, [st(party=party), st(party=party)])
    rec.tables = NS(species=lambda i: NS(name="S", gender_ratio=ratio), move=lambda i: NS(name="Tackle"))
    rec.emit(type, data, state=st(party=party))
    return rec, d, next(e for e in events(d) if e["type"] == type)["data"]


def test_pc_catch_gender_from_personality(tmp_path):
    for i, (ratio, pers, want) in enumerate([(254, 0x1FF, "F"),      # female only (Nidoran F): any personality
                                              (0, 0x00, "M"),         # male only
                                              (127, 0x17E, "F"),      # 50/50: low byte 126 < 127
                                              (127, 0x27F, "M"),      # low byte 127 = the threshold: male
                                              (31, 0x1E, "F"), (31, 0x1F, "M")]):
        got = _pc_look(tmp_path / str(i), "catch", {"species": 30, "personality": pers, "level": 5}, ratio)[2]
        assert (got["gender"], got["shiny"], got["unknown"]) == (want, None, ["shiny"]), (ratio, pers)
        assert "moves" not in got and "nature" not in got   # nothing read from a party member


def test_pc_catch_genderless_is_known_none(tmp_path):
    got = _pc_look(tmp_path, "catch", {"species": 81, "personality": 5, "level": 5}, 255)[2]
    assert got["gender"] is None and got["unknown"] == ["shiny"]   # genderless is known, not unread


def test_pc_gift_gender_from_personality(tmp_path):
    got = _pc_look(tmp_path, "gift", {"species": 30, "personality": 3, "level": 5}, 254)[2]
    assert got["gender"] == "F" and got["shiny"] is None and got["unknown"] == ["shiny"]
    got = _pc_look(tmp_path / "x", "gift", {"species": 1, "personality": 200, "level": 5}, 31)[2]
    assert got["gender"] == "M"


def test_party_catch_reads_the_party_member(tmp_path):
    p = mon(0x10, species=280)
    p.shiny, p.nature, p.moves = False, 3, [33, 45, 0, 0]
    got = _pc_look(tmp_path, "catch", {"species": 280, "personality": 0x10, "level": 5}, 127, party=[p])[2]
    assert got["gender"] == "F" and got["shiny"] is False and got["nature"] == "Adamant"
    assert got["moves"] == ["Tackle", "Tackle"] and "unknown" not in got


def test_pc_catch_unreadable_gender(tmp_path):
    for i, data in enumerate([{"personality": 5, "level": 5}, {"species": 30, "level": 5}]):
        got = _pc_look(tmp_path / str(i), "catch", data, 127)[2]
        assert got["gender"] is None and got["shiny"] is None and got["unknown"] == ["shiny", "gender"]
    rec, d = make(tmp_path / "boom", [st(), st()])

    def boom(i):
        raise KeyError(i)

    rec.tables = NS(species=boom, move=lambda i: NS(name="Tackle"))
    rec.emit("catch", {"species": 999, "personality": 5, "level": 5}, state=st(party=[mon(7)]))
    got = next(e for e in events(d) if e["type"] == "catch")["data"]
    assert got["gender"] is None and got["unknown"] == ["shiny", "gender"]


def test_cast_json_takes_a_pc_catch_gender(tmp_path):
    rec, d, got = _pc_look(tmp_path, "catch", {"species": 30, "personality": 0x0102, "level": 5}, 254)
    rec._cast_dirty = True
    rec._write_cast()
    m = json.loads((d / "cast.json").read_text())["members"]["00000102"]
    assert m["gender"] == "F" and m["shiny"] is None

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
                                 "personality": 1100000021, "verdict": "counts", "uses_area": True}, **rb),
           ev(976, "nickname", {"personality": 1100000021, "name": "Buoybell", "species": 433, "where": "party",
                                "party_slot": 5}, **rb),
           ev(977, "party_change", {"added": [{"personality": 1100000021, "species": 433, "nickname": "Buoybell",
                                               "level": 6}], "removed": [], "reordered": False}, **rb),
           ev(981, "battle_end", {"outcome": "caught", "late": True, "reason": "caught"}, **rb),
           ev(983, "heal", {"where": "pokemon_center"}, **rb),
           ev(984, "encounter_end", {"encounter": "e000929", "outcome": "caught"}, **rb),
           ev(985, "catch", {"encounter": "e000929", "species": 433, "family": 433, "personality": 1100000021,
                             "nickname": None, "level": 6, "in_party": True, "shiny": False, "nature": "Docile",
                             "gender": "F", "moves": ["Wrap", "Growl"]}, **rb)]
    m = build_cast(log, None)["members"][f"{1100000021:08x}"]
    assert m["nickname"] == "Buoybell" and m["met"]["area"] == "Rustboro City" and m["status"] == "party"
    assert m["moments"][0]["line"] == "Caught Buoybell at level 6"
    led = RunLedger.from_events(log)
    got = led.party_mons[1100000021]
    assert got["nickname"] == "Buoybell" and got["via"] == "catch" and got["area_key"] == "rustboro-city"
    assert "Buoybell" in led.nicknames


# -- round 4 (Task 11): deaths in words, renames, links, loans ------------------------------------------------------
from pipeline.run.cast import cause_text  # noqa: E402

WINONA = {"battle": "trainer", "trainer": "Leader Winona", "attacker": {"species": "Altaria"}, "move": "Dragon Breath"}


def test_cause_text_in_words():
    assert cause_text(WINONA) == "Foe Altaria's Dragon Breath (Leader Winona)"
    assert cause_text({"battle": "wild", "attacker": {"species": "Masquerain", "side": "foe"}, "move": "Bubble Beam"}) \
        == "a wild Masquerain's Bubble Beam"
    assert cause_text({"battle": "wild", "self": True, "move": "Double-Edge"}) == "its own Double-Edge"
    assert cause_text({"battle": "wild", "self": True, "self_kind": "confusion"}) == "hurt itself in its confusion"
    assert cause_text({"battle": "wild", "unknown": ["opponent", "move"]}) == "cause unknown"
    assert cause_text({"opponent": 2}, {"attacker": "Wild Heracross", "move": "Vine Whip"}) == "Wild Heracross's Vine Whip"
    assert cause_text("x") == "cause unknown"


def test_death_line_is_words_and_burial_keeps_dead():
    log = [ev(1, "gift", {"species": 1, "personality": 1, "nickname": "Gale", "level": 5}),
           ev(2, "faint", {"personality": 1, "battle_kind": "trainer", "trainer": "Leader Winona"}),
           ev(3, "death", {"personality": 1, "species": 1, "cause": WINONA, "cause_event": "e000002"}),
           ev(4, "pc_deposit", {"personality": 1, "why": "bury"}),
           ev(5, "party_change", {"removed": [{"personality": 1}]})]
    m = build_cast(log, None)["members"]["00000001"]
    assert m["moments"][-1]["line"] == "Died: Foe Altaria's Dragon Breath (Leader Winona)" and m["status"] == "dead"


def test_a_grind_death_written_after_the_next_start_takes_its_faints_battle():
    """grind writes a death after the next battle's battle_start; its cause_event names the faint of the battle before."""
    log = [ev(1, "gift", {"species": 1, "personality": 1, "nickname": "Gale", "level": 5}),
           ev(2, "battle_start", {"kind": "trainer", "trainer": "Hiker Ed"}),
           ev(3, "faint", {"personality": 1, "battle_kind": "trainer", "trainer": None,
                           "hit": {"attacker": "Foe Geodude", "move": "Rock Throw"}}),
           ev(4, "battle_end", {"outcome": "won"}),
           ev(5, "battle_start", {"kind": "wild"}),
           ev(6, "death", {"personality": 1, "cause": {"battle": "wild", "opponent": 74}, "cause_event": "e000003"})]
    m = build_cast(log, None)["members"]["00000001"]
    assert m["moments"][-1]["line"] == "Died: Foe Geodude's Rock Throw"
    c = {"battle": "wild", "attacker": {"species": "Geodude"}, "move": "Rock Throw"}
    log[5]["data"]["cause"] = c
    m = build_cast(log, None)["members"]["00000001"]
    assert m["moments"][-1]["line"] == "Died: Foe Geodude's Rock Throw (Hiker Ed)"


def test_an_unnamed_pokemon_takes_its_new_species_name_on_evolving():
    names = {255: "Torchic", 256: "Combusken", 257: "Blaziken"}
    log = [ev(1, "gift", {"species": 255, "personality": 1, "nickname": "TORCHIC", "level": 5}),
           ev(2, "evolution", {"decision": "allow", "from": "Torchic", "to": "Combusken", "to_species": 256, "personality": 1}),
           ev(3, "gift", {"species": 255, "personality": 2, "nickname": "Ember", "level": 5}),
           ev(4, "evolution", {"decision": "allow", "from": "Torchic", "to": "Combusken", "to_species": 256, "personality": 2})]
    mem = build_cast(log, None)["members"]
    assert mem["00000001"]["nickname"] == "Combusken" and mem["00000002"]["nickname"] == "Ember"
    # an evolution the log missed: the old name is the member's species; an old event carries ids
    log = [ev(1, "gift", {"species": 255, "personality": 1, "nickname": "Torchic", "level": 5}),
           ev(2, "evolution", {"decision": "allow", "from": "Combusken", "to": "Blaziken", "to_species": 257,
                               "personality": 1}),
           ev(3, "evolution", {"decision": "allow", "from": 257, "to": 258, "to_species": 258, "personality": 1})]
    m = build_cast(log, None, species_name=lambda i: {**names, 258: "Torkoal"}[i])["members"]["00000001"]
    assert m["nickname"] == "Torkoal" and m["moments"][-1]["line"] == "Evolved from Blaziken into Torkoal"
    assert build_cast(log[:2], None)["members"]["00000001"]["nickname"] == "Torchic"   # no names: never guessed


def test_a_gift_to_the_pc_is_benched_and_an_unread_level_is_left_out():
    log = [ev(1, "gift", {"species": 1, "personality": 1, "nickname": "Kelp", "level": None, "unknown": ["level"],
                          "where": "box"})]
    m = build_cast(log, None)["members"]["00000001"]
    assert m["status"] == "benched" and m["moments"][0]["line"] == "Received Kelp"


def test_battle_info_names_the_first_battle():
    log = [ev(1, "gift", {"species": 1, "personality": 1, "nickname": "Gale", "level": 5}),
           ev(2, "battle_start", {"kind": "trainer", "party": [{"personality": 1, "hp": 9}]}),
           ev(3, "battle_info", {"battle_start": "e000002", "trainer": "Youngster Joey", "trainer_basis": "text"})]
    m = build_cast(log[:2], None)["members"]
    assert m["00000001"]["moments"][-1]["line"] == "First battle: trainer fight"
    fold_cast = __import__("pipeline.run.cast", fromlist=["fold_cast"]).fold_cast
    fold_cast(m, log[2:], None)      # the name comes in a later call
    assert m["00000001"]["moments"][-1]["line"] == "First battle: Youngster Joey fight"


def test_a_lent_party_is_not_ours_and_ours_are_away():
    log = [ev(1, "gift", {"species": 1, "personality": 1, "nickname": "Gale", "level": 5}),
           ev(2, "party_change", {"added": [{"personality": 50}], "removed": [{"personality": 1}]}),
           ev(3, "rule_note", {"note": "temporary_party", "added": [{"personality": 50, "species": 2, "level": 9}],
                               "removed": [{"personality": 1, "species": 1}]}),
           ev(4, "battle_start", {"kind": "trainer", "party": [{"personality": 50, "hp": 9}]})]
    mem = build_cast(log, None)["members"]
    assert list(mem) == ["00000001"] and mem["00000001"]["status"] == "away"
    log.append(ev(5, "party_change", {"added": [{"personality": 1}], "removed": [{"personality": 50}]}))
    assert build_cast(log, None)["members"]["00000001"]["status"] == "party"


def test_an_unread_catch_is_linked_to_the_pokemon_named_later():
    log = [ev(1, "catch", {"species": 63, "personality": None, "nickname": None, "level": 8, "in_party": None}),
           ev(2, "nickname", {"personality": 77, "species": 63, "name": "Blink", "where": "box", "box": 0, "box_slot": 1,
                              "slots_from": 0}),
           ev(3, "rule_note", {"note": "catch_named_in_box", "catch": "e000001", "personality": 77, "species": 63,
                               "name": "Blink", "unknown": ["identity"]})]
    m = build_cast(log, None)["members"]["0000004d"]
    assert m["nickname"] == "Blink" and m["level"] == 8 and m["status"] == "benched" and m["met"]["event"] == "e000001"
    assert m["moments"][0]["line"] == "Caught Blink at level 8" and "identity" in m["unknown"]
    seen = [ev(1, "catch", {"species": 63, "personality": None, "level": 8}),
            ev(2, "rule_note", {"note": "catch_seen_in_party", "catch": "e000001", "personality": 77, "species": 63,
                                "name": "Blink", "unknown": ["identity"]})]
    assert build_cast(seen, None)["members"]["0000004d"]["status"] == "party"


def test_a_link_note_in_a_later_call_than_its_catch_never_raises():
    from pipeline.run.cast import fold_cast
    mem = fold_cast({}, [ev(1, "catch", {"species": 63, "personality": None, "level": 8, "in_party": False})], None)
    fold_cast(mem, [ev(2, "nickname", {"personality": 77, "species": 63, "name": "Blink", "where": "box"}),
                    ev(3, "rule_note", {"note": "catch_named_in_box", "catch": "e000001", "personality": 77,
                                        "species": 63, "name": "Blink", "unknown": ["identity"]})], None)
    m = mem["0000004d"]
    assert m["nickname"] == "Blink" and m["met"]["event"] == "e000001" and m["status"] == "benched"
    assert m["level"] is None and "level" in m["unknown"] and m["moments"][0]["line"] == "Caught Blink"


def test_an_unnamed_member_takes_the_name_its_later_events_carry():
    for later in (ev(2, "death", {"personality": 1, "species": 1, "nickname": "Spray", "cause": {}}),
                  ev(2, "pc_deposit", {"personality": 1, "species": 1, "nickname": "Spray"}),
                  ev(2, "pc_withdraw", {"personality": 1, "species": 1, "nickname": "Spray"}),
                  ev(2, "level_up", {"personality": 1, "mon": "Spray", "level": 6})):
        log = [ev(1, "catch", {"species": 1, "personality": 1, "nickname": None, "level": 5}), later]
        assert build_cast(log, None)["members"]["00000001"]["nickname"] == "Spray", later["type"]
    log = [ev(1, "catch", {"species": 1, "personality": 1, "nickname": "Gale", "level": 5}),
           ev(2, "level_up", {"personality": 1, "mon": "Other", "level": 6})]
    assert build_cast(log, None)["members"]["00000001"]["nickname"] == "Gale"     # a known name is never replaced


def test_a_hatched_egg_drops_its_placeholder_name():
    log = [ev(1, "gift", {"species": 1, "personality": 1, "nickname": "EGG", "level": 1, "egg": True}),
           ev(2, "hatch", {"personality": 1, "species": 1, "level": 1, "nickname": None})]
    assert build_cast(log, None)["members"]["00000001"]["nickname"] is None
    log[1]["data"]["nickname"] = "Pichu"
    assert build_cast(log, None)["members"]["00000001"]["nickname"] == "Pichu"


def _g(personality, species):   # a gender_of: species 81 genderless, 30 female only, else 50/50 on the low byte
    from pipeline.battle.state import _gender
    return _gender(personality, {81: 255, 30: 254}.get(species, 127))


def _gm(data, gender_of=_g, t="catch"):
    return build_cast([ev(1, t, {"level": 5, **data})], None, gender_of=gender_of)["members"]


def test_cast_fills_a_catchs_missing_gender_from_its_personality():
    m = _gm({"species": 1, "personality": 0x17E, "gender": None, "unknown": ["shiny", "gender"]})["0000017e"]
    assert m["gender"] == "F" and m["unknown"] == ["shiny", "ball"]          # other unknowns kept
    m = _gm({"species": 30, "personality": 3, "gender": None, "unknown": ["gender"]}, t="gift")["00000003"]
    assert m["gender"] == "F" and "gender" not in m["unknown"]
    assert _gm({"species": 1, "personality": 0x27F})["0000027f"]["gender"] == "M"   # an old event: no gender, no unknown


def test_cast_genderless_fill_is_known_none():
    m = _gm({"species": 81, "personality": 5, "gender": None, "unknown": ["gender"]})["00000005"]
    assert m["gender"] is None and "gender" not in m["unknown"]


def test_cast_gender_of_failure_keeps_it_unknown():
    def boom(p, s):
        raise KeyError(s)

    m = _gm({"species": 999, "personality": 5, "gender": None, "unknown": ["shiny", "gender"]}, boom)["00000005"]
    assert m["gender"] is None and m["unknown"] == ["shiny", "gender", "ball"]


def test_cast_gender_fill_leaves_known_genders_and_no_callback_alone():
    calls = []
    m = _gm({"species": 1, "personality": 0x17E, "gender": "M"}, lambda p, s: calls.append(p) or "F")["0000017e"]
    assert m["gender"] == "M" and not calls
    m = _gm({"species": 1, "personality": 0x17E, "gender": None, "unknown": ["gender"]}, None)["0000017e"]
    assert m["gender"] is None and "gender" in m["unknown"]


def test_cast_gender_fill_needs_a_species():
    calls = []
    mem = _gm({"species": None, "personality": 5, "gender": None, "unknown": ["gender"]}, lambda p, s: calls.append(p) or "F")
    m = next(iter(mem.values()))
    assert m["gender"] is None and "gender" in m["unknown"] and not calls


def test_cast_fills_the_gender_of_a_catch_linked_later():
    log = [ev(1, "catch", {"species": 63, "personality": None, "level": 8, "unknown": ["gender"]}),
           ev(2, "nickname", {"personality": 0x17E, "species": 63, "name": "Blink", "where": "box"}),
           ev(3, "rule_note", {"note": "catch_named_in_box", "catch": "e000001", "personality": 0x17E, "species": 63,
                               "name": "Blink", "unknown": ["identity"]})]
    m = build_cast(log, None, gender_of=_g)["members"]["0000017e"]
    assert m["nickname"] == "Blink" and m["gender"] == "F" and "gender" not in m["unknown"]


def test_recorder_rebuild_fills_an_old_members_gender(tmp_path):
    rec, d = make(tmp_path, [st(), st()])

    def boom(i):
        raise KeyError(i)

    rec.tables = NS(species=boom, move=lambda i: NS(name="Tackle"))   # the catch is logged with its gender unread
    rec.emit("catch", {"species": 30, "personality": 0x0102, "level": 5}, state=st(party=[mon(7)]))
    assert next(e for e in events(d) if e["type"] == "catch")["data"]["gender"] is None
    rec.tables = NS(species=lambda i: NS(name="S", gender_ratio=254), move=lambda i: NS(name="Tackle"))
    rec._cast_members, rec._cast_dirty = None, True                    # whole-log rebuild
    rec._write_cast()
    m = json.loads((d / "cast.json").read_text())["members"]["00000102"]
    assert m["gender"] == "F" and "gender" not in m["unknown"]
