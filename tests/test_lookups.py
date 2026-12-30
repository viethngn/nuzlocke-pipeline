"""Lookup tools over the tracked extracted/ json of the Seaglass ROM (no ROM file needed)."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import Rules

EXT = Path(__file__).resolve().parent.parent / "roms" / "seaglass-3.0-b9f4d332" / "extracted"
pytestmark = pytest.mark.skipif(not (EXT / "areas.json").exists(), reason="extracted json not present")


@pytest.fixture(scope="module")
def ex():
    return L.Extracted(EXT)


def ledger(ex, caught_species=(), badges=0, rules=None):
    led = RunLedger(families=ex.families(rules))
    led.badges = badges
    for s in caught_species:
        led.families_caught.add(ex.families(rules)[s])
    return led


def sid(ex, name):
    return next(i for i, v in ex.species.items() if v["name"] == name)


def test_route102_land_families_sum_to_100(ex):
    out = L.area_info(ex, area="Route 102")
    fams = out["by_map"][0]["methods"]["land"]["families"]
    assert abs(sum(f["chance"] for f in fams) - 100) < 0.5
    assert "odds_new" not in out["by_map"][0]["methods"]["land"] and "encounter_used" not in out


def test_odds_new_renormalised_after_dupe(ex):
    fam = ex.families(None)
    pooch = fam[sid(ex, "Poochyena")]
    out = L.area_info(ex, ledger(ex, [sid(ex, "Poochyena")]), None, Rules(), area="route-102")
    land = out["by_map"][0]["methods"]["land"]
    names = {f["family_name"] for f in land["families"] if not f["new"]}
    assert ex.sname(pooch) in names
    assert ex.sname(pooch) not in land["odds_new"]
    assert abs(sum(land["odds_new"].values()) - 100) < 0.2
    fresh = L.area_info(ex, ledger(ex), None, Rules(), area="route-102")["by_map"][0]["methods"]["land"]
    assert fresh["odds_new"][ex.sname(sid(ex, "Wurmple"))] < land["odds_new"][ex.sname(sid(ex, "Wurmple"))]


def test_odds_all_caught(ex):
    a = ex.areas["route-102"]
    caught = [s["species"] for s in a["encounters"]["land"]["slots"]]
    land = L.area_info(ex, ledger(ex, caught), None, Rules(), area="route-102")["by_map"][0]["methods"]["land"]
    assert land["odds_new"] == {} and land["all_caught"] is True


def test_hidden_slots_without_chances_say_odds_unknown(ex):
    out = L.area_info(ex, ledger(ex), None, Rules(), area="route-101")
    hidden = [m["methods"]["hidden"] for m in out["by_map"] if "hidden" in m["methods"]]
    assert hidden and all(h["odds_new"] is None and "odds_new" in h["unknown"] and not h["all_caught"] for h in hidden)


def test_water_opens_with_badge5(ex):
    before = L.area_info(ex, ledger(ex, badges=4), None, Rules(), area="route-104")["by_map"][0]["methods"]["water"]
    assert before["open"] is False and "Surf" in before["opens"] and "badge 5" in before["opens"]
    after = L.area_info(ex, ledger(ex, badges=5), None, Rules(), area="route-104")["by_map"][0]["methods"]["water"]
    assert after["open"] is True and "opens" not in after


def test_here_uses_state_map_and_area_used(ex):
    led = ledger(ex)
    led.areas_used["route-102"] = "ev1"
    out = L.area_info(ex, led, NS(map_group=0, map_num=17, badges=0), Rules(), area="here")
    assert out["id"] == "route-102" and out["encounter_used"] is True


def test_unknown_area_did_you_mean(ex):
    out = L.area_info(ex, area="Rout 102")
    assert out["error"] and "Route 102" in out["did_you_mean"]


def test_species_info_ralts(ex):
    out = L.species_info(ex, name="ralts")
    assert out["catch_rate"] == 235 and out["family"]["name"] == "Ralts"
    assert any(l["area"] == "route-102" for l in out["locations"])
    assert "run" not in out
    run = L.species_info(ex, ledger(ex, [sid(ex, "Ralts")]), None, Rules(), name="Ralts")
    assert run["run"] == {"family_caught": True, "family_dead": False}


def test_species_level_up_capped_with_run(ex):
    full = L.species_info(ex, name="Ralts")["level_up"]
    capped = L.species_info(ex, ledger(ex), None, Rules(), name="Ralts")
    assert capped["level_cap"] == 15 and len(capped["level_up"]) <= len(full)
    assert all(m["level"] <= 15 for m in capped["level_up"])


def test_species_typo(ex):
    out = L.species_info(ex, name="Ralst")
    assert "Ralts" in out["did_you_mean"]


def test_next_boss_zero_badges(ex):
    out = L.next_boss(ex, ledger(ex), None, Rules())
    assert out["boss"]["name"] == "Roxanne" and out["cap"] == 15 and out["boss"]["team"]
    assert out["badges"] == 0
    assert L.next_boss(ex)["assumed_badges"] == 0


def test_boss_info(ex):
    out = L.boss_info(ex, name_or_id="roxanne-265")
    assert out["team"][0]["moves"] and out["cap"] == 15
    assert L.boss_info(ex, name_or_id="Roxanne")["id"] == "roxanne-265"
    many = L.boss_info(ex, name_or_id="Brendan")    # 16 rival sheets: the badge-1 ones as sheets, the rest in other_teams
    hits = [b for b in ex.bosses if b["name"].lower() == "brendan"]
    assert {(s["segment"], *s["maps"]) for s in many["sheets"]} == {("badge-1", "Route 103")}
    assert len(many["sheets"]) + len(many["other_teams"]) == len(hits) > 12
    assert all(t["team"] for t in many["other_teams"])
    assert [(t["id"], t["segment"], t["what"].split(":")[0], len(t["team"]) > 3) for t in
            L.boss_info(ex, name_or_id="Winona")["other_teams"]] == [
        (f"winona-{i}", None, "rematch", True) for i in range(790, 794)]
    bad = L.boss_info(ex, name_or_id="Roxane")
    assert "error" in bad and bad["did_you_mean"]


def test_boss_info_shows_bag_ivs_possible_abilities_and_tile(tmp_path):
    import json
    ivs = {"hp": 31, "atk": 31, "def": 31, "spe": 31, "spa": 31, "spd": 31}
    mon = {"species": 327, "species_name": "Spinda", "level": 20, "move_names": ["Tackle"], "item_name": None,
           "ability_name": None, "ivs": ivs}
    files = {
        "species": {"327": {"name": "Spinda", "abilities": ["Own Tempo", "Tangled Feet", "Contrary"]}},
        "trainers": [{"id": 270, "name": "Winona", "items": [{"item": 21, "item_name": "Hyper Potion"},
                                                              {"item": 21, "item_name": "Hyper Potion"}]}],
        "bosses": {"bosses": [{"id": "winona-270", "trainer": 270, "name": "Winona", "maps": ["12.1"],
                               "team": [mon, {**mon, "ability_name": "Contrary"}]}], "segments": []},
        "script_events": [{"type": "trainer_battle", "map": "12.1", "map_name": "Fortree City", "x": 15, "y": 2,
                           "trainer": 270}, {"type": "trainer_battle", "map": "12.1", "x": 15, "y": 2, "trainer": 270}],
    }
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    v = L.boss_info(L.Extracted(tmp_path), name_or_id="winona-270")
    assert v["items"] == ["Hyper Potion", "Hyper Potion"]
    spinda, known = v["team"]
    assert spinda["species_id"] == 327        # forms share a name: the id says which Pokemon it is
    # a species.json from before hidden_ability: the old list, flagged
    assert spinda["ability_one_of"] == ["Own Tempo", "Tangled Feet", "Contrary"] and spinda["may_include_hidden"]
    assert known["ability"] == "Contrary" and "ability_one_of" not in known and spinda["ivs"] == ivs
    assert "ability" not in spinda and "may_include_hidden" not in known
    assert v["at"] == [{"map": "12.1", "map_name": v["at"][0]["map_name"], "x": 15, "y": 2}] and v["at"][0]["map_name"]
    assert "at_unknown" not in v
    files["species"]["327"]["hidden_ability"] = "Contrary"      # the hidden slot is never a trainer mon's
    files["trainers"] = []                                     # no trainer record: its bag is unknown
    files["script_events"] = [{**files["script_events"][0], "x": 3, "y": 4}, files["script_events"][0]]
    for k in ("species", "trainers", "script_events"):
        (tmp_path / f"{k}.json").write_text(json.dumps(files[k]))
    v = L.boss_info(L.Extracted(tmp_path), name_or_id="winona-270")
    assert v["team"][0]["ability_one_of"] == ["Own Tempo", "Tangled Feet"] and "may_include_hidden" not in v["team"][0]
    assert v["items"] == "unknown"
    assert [(p["x"], p["y"]) for p in v["at"]] == [(3, 4), (15, 2)]      # a trainer who stands in two places
    (tmp_path / "script_events.json").write_text("[]")      # no event: the tile is unknown, never guessed
    v = L.boss_info(L.Extracted(tmp_path), name_or_id="winona-270")
    assert v["at"] == [] and v["at_unknown"] is True


def test_boss_info_falls_back_to_any_trainer_by_name(tmp_path):
    """Wally is no boss (no rule makes him one): boss_info still shows his team, boss false; two Wallys: matches."""
    import json
    mon = {"species": 280, "species_name": "Ralts", "level": 16, "move_names": ["Growl"], "item_name": None,
           "ability_name": "Trace"}
    wally = {"id": 656, "class_name": "Pkmn Trainer", "name": "Wally", "maps": ["0.2"], "party": [mon], "items": []}
    files = {"species": {}, "trainers": [wally],
             "bosses": {"bosses": [{"id": "roxanne-265", "trainer": 265, "name": "Roxanne", "maps": [], "team": []}],
                        "segments": []},
             "script_events": [{"type": "trainer_battle", "map": "0.2", "x": 8, "y": 6, "trainer": 656}]}
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    v = L.boss_info(L.Extracted(tmp_path), name_or_id="Wally")
    assert (v["id"], v["kind"], v["segment"], v["cap"], v["boss"]) == ("wally-656", "trainer", None, None, False)
    assert [t["species"] for t in v["team"]] == ["Ralts"] and [(p["x"], p["y"]) for p in v["at"]] == [(8, 6)]
    assert L.boss_info(L.Extracted(tmp_path), name_or_id="wally-656")["boss"] is False
    (tmp_path / "trainers.json").write_text(json.dumps([wally, {**wally, "id": 519, "maps": ["24.43"]}]))
    many = L.boss_info(L.Extracted(tmp_path), name_or_id="wally")
    assert many["did_you_mean"] == ["wally-656", "wally-519"] and all(m["boss"] is False for m in many["matches"])
    assert "error" in L.boss_info(L.Extracted(tmp_path), name_or_id="Nobody")


def test_boss_info_stored_nature_reaches_the_matchup(tmp_path, monkeypatch):
    """A stored nature (trainers.json byte 29) replaces the five-nature worst case; without one it stays. Unread IVs
    (31), every possible ability, the entry weather and Intimidate's -1 stay in both."""
    import json
    from pipeline.battle import matchup as M
    from tests.test_matchup import R9, FakeCalc, Tables, member
    mon = {"species": 327, "species_name": "Spinda", "level": 20, "move_names": ["Tackle"], "item_name": None,
           "ability_name": None, "ivs": None}
    files = {"species": {"327": {"name": "Spinda", "abilities": ["Intimidate", "Drought", "Contrary"],
                                 "hidden_ability": "Contrary"}},
             "trainers": [],
             "bosses": {"bosses": [{"id": "w-270", "trainer": 270, "name": "W", "maps": [],
                                    "team": [{**mon, "nature": "Hardy"}, mon,
                                             {**mon, "ability_name": "Drought", "ability_basis": "rule"}]}],
                        "segments": []},
             "script_events": []}
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    view = L.boss_info(L.Extracted(tmp_path), name_or_id="w-270")
    assert view["team"][0]["nature"] == "Hardy" and "nature" not in view["team"][1]
    assert view["team"][2]["ability"] == "Drought" and view["team"][2]["ability_basis"] == "rule"
    runs = []
    real = M.battle_preview
    monkeypatch.setattr(M, "battle_preview", lambda st, *a, **k: runs.append(st) or real(st, *a, **k))
    out = []
    for t in view["team"][:2]:
        runs.clear()
        row = M.boss_matchup({"team": [t]}, [member(51, "Tern", [12])], Tables(), FakeCalc(), R9)[0]
        out.append((row, list(runs)))
    (known, kr), (unknown, ur) = out
    assert {r.foe.nature for r in kr} == {"Hardy"} and known["nature"] == "Hardy"
    assert known["worst_case_over"] == "abilities Intimidate, Drought"
    assert {r.foe.nature for r in ur} == set(M._WORST_NATURES) and unknown["worst_case_over"].endswith("; nature")
    for row, rs in out:
        assert {r.foe.ability for r in rs} == {"Intimidate", "Drought"}
        assert all(r.foe.ivs == {k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")} for r in rs)
        assert row["field"] == "sun may be up (foe's Drought)" and any(r.field.get("weather") == "sun" for r in rs)
        assert all(r.player.boosts["atk"] == (-1 if r.foe.ability == "Intimidate" else 0) for r in rs)


def test_boss_info_rival_lists_every_variant_with_its_tags(ex):
    # tides-04: starter Mudkip. The tools never pick a variant for the run: every fight is listed, tagged raw.
    led = RunLedger.from_events([{"type": "gift", "data": {"species": sid(ex, "Mudkip"), "personality": 1,
                                                           "why": "starter"}}], families=ex.families(None))
    assert led.starter == sid(ex, "Mudkip")
    for name in ("May", "Brendan"):
        every = L.boss_info(ex, name_or_id=name)
        out = L.boss_info(ex, led, None, Rules(), name_or_id=name)
        assert out == {**every, "level_cap": 15} and "variants_left_out" not in out      # the run's starter picks nothing
        # D-289: the upcoming fight is Route 103 (the Rustboro fight of the same segment is another fight)
        assert {m["for_starter"] for m in out["sheets"]} == {"Mudkip", "Treecko", "Torchic"}   # not the run's alone
        assert all(m["maps"] == ["Route 103"] for m in out["sheets"]) and out["team_note"] == L.TEAM_NOTE
        r103 = {m["for_starter"]: m for m in out["sheets"]}
        assert [t["species"] for t in r103["Mudkip"]["team"]] == ["Treecko"] or name == "Brendan"
        team = L.boss_info(ex, led, None, Rules(), name_or_id=r103["Mudkip"]["id"])
        assert team["for_starter"] == "Mudkip" and team["team_note"] == L.TEAM_NOTE
    may = L.boss_info(ex, led, None, Rules(), name_or_id="may-535")     # another starter's fight: shown, tagged
    assert may["for_starter"] == "Torchic" and [t["species"] for t in may["team"]] == ["Mudkip"]
    assert "for_starter" not in L.boss_info(ex, name_or_id="may-854")      # a plain trainer: no tags


def test_find_item_potion_shop(ex):
    out = L.find_item(ex, name="Potion")
    assert out["shops"] and out["shops"][0]["area_name"]
    flagged = L.find_item(ex, name="Max Revive", flag_set=lambda f: f == 1039)
    assert any(r.get("taken") for r in flagged["item_balls"])


def test_find_item_keeps_gift_quantity(ex):
    gifts = L.find_item(ex, name="Wishing Star")["gifts"]
    assert sorted(g.get("quantity") for g in gifts if g.get("quantity")) == [3, 4, 5]


def test_find_item_lists_what_a_rock_can_hold_apart_from_the_gifts():
    hns = L.Extracted(EXT.parent.parent / "pokemon-hns-79ee6df0" / "extracted")
    out = L.find_item(hns, name="Yellow Shard", flag_set=lambda f: False)
    assert out["obstacles"] and all(r["obstacle"] == "rock_smash" and r["one_of_several"] and "taken" not in r and r["area_name"]
                                    for r in out["obstacles"])
    assert not any("obstacle" in r for r in out["gifts"])
    assert "obstacles" not in L.find_item(hns, name="Potion")                       # only where there are some


def test_item_info_net_ball(ex):
    out = L.item_info(ex, name="Net Ball")
    assert out["ball"]["modifier"] == 1.0 and out["ball"]["modifier_when"] > 1.0
    assert "Bug" in out["ball"]["when"]
    assert L.item_info(ex, name="Net Ball", bag={L.item_info(ex, name="Net Ball")["id"]: 3})["in_bag"] == 3


def test_held_ball_items_are_not_poke_balls(ex):
    for name in ("Smoke Ball", "Light Ball", "Iron Ball", "Snowball"):
        assert "ball" not in L.item_info(ex, name=name), name
    assert L.item_info(ex, name="Quick Ball")["ball"]


def test_item_typo(ex):
    out = L.item_info(ex, name="Net Bal")
    assert out.get("name") == "Net Ball" or "Net Ball" in out.get("did_you_mean", [])
    out2 = L.find_item(ex, name="Poshun")
    assert "error" in out2 and isinstance(out2["did_you_mean"], list)


def test_mcp_tools_without_run_or_emulator(monkeypatch):
    from pipeline import mcp_server as M

    monkeypatch.setenv("NUZ_ROM_ID", "seaglass-3.0-b9f4d332")
    monkeypatch.setattr("pipeline.run.context.active_run", lambda: None)
    monkeypatch.setattr(M, "_get_ctx", lambda: (_ for _ in ()).throw(M.ProfileError("no emulator")))
    M._ctx.pop("lookup_ex", None)
    out = M.area_info("Route 102")
    assert out["id"] == "route-102" and "encounter_used" not in out
    assert M.item_info("Net Ball")["ball"]["modifier_when"] > 1
    assert "did_you_mean" in M.species_info("Ralst")
    assert M.next_boss()["assumed_badges"] == 0
    assert M.find_item("Potion")["shops"]
    assert "error" in M.area_info("here")        # no state, no area
    monkeypatch.delenv("NUZ_ROM_ID")
    assert "error" in M.boss_info("x")           # no ROM: an error, not a raise


def test_here_puts_current_map_first_and_maps_not_averaged(ex):
    out = L.area_info(ex, ledger(ex), NS(map_group=0, map_num=17), Rules(), area="here")
    assert out["by_map"][0].get("current") is True and "0.17" in out["by_map"][0]["maps"]
    assert "methods" not in out
    multi = next(i for i, x in ex.areas.items() if len({repr(t) for t in L._map_tables(x).values()}) > 1)
    assert len(L.area_info(ex, area=multi)["by_map"]) > 1


def test_mcp_flags_and_gen(monkeypatch):
    from pipeline import mcp_server as M

    monkeypatch.setenv("NUZ_ROM_ID", "seaglass-3.0-b9f4d332")
    monkeypatch.setattr("pipeline.run.context.active_run", lambda: None)
    st = NS(flags=b"\x01" * 400, flag=lambda n: n == 1039)
    monkeypatch.setattr(M, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(M, "read_state", lambda c, p: st)
    M._ctx.pop("lookup_ex", None)
    out = M.find_item("Max Revive")
    assert any(r.get("taken") for r in out["item_balls"])
    ball = M.item_info("Net Ball")["ball"]
    from pipeline.rom.profile import load_profile
    mech = load_profile("seaglass-3.0-b9f4d332").mechanics or {}
    assert ball.get("gen_assumed", False) == ("gen" not in mech)
    assert ball["gen"] == int(mech.get("gen", 9))


def _water(ex, led, **kw):
    return L.area_info(ex, led, None, Rules(), area="route-104", **kw)["by_map"][0]["methods"]["water"]


def test_water_opens_names_hm_in_tmhm_pocket_and_badge(ex):
    bag = {"TM/HM": [{"id": 1, "name": "Hm01", "qty": 1}], "Key Items": []}
    w = _water(ex, ledger(ex, badges=0), bag=bag)
    assert w["open"] is False and w["opens"] == "Hm03 (Surf) in the TM/HM pocket + badge 5"
    w = _water(ex, ledger(ex, badges=5), bag=bag)          # badge but no HM item
    assert w["open"] is False and w["opens"] == "Hm03 (Surf) in the TM/HM pocket"
    hm3 = ex.areas["route-104"]["encounters"]["water"]["requires"][0]["item"]
    w = _water(ex, ledger(ex, badges=5), bag={"TM/HM": [{"id": hm3, "name": "Hm03", "qty": 1}]})
    assert w["open"] is True and "opens" not in w and not w.get("item_check")


def test_bag_pocket_not_discovered_is_said_not_guessed(ex):
    w = _water(ex, ledger(ex, badges=5), bag={"TM/HM": "not_discovered"})
    assert w["open"] is None and "not_discovered" in w["item_check"]
    assert _water(ex, ledger(ex, badges=2), bag={"TM/HM": "not_discovered"})["open"] is False
    w = _water(ex, ledger(ex, badges=5), bag={"TM/HM": []}, bag_flags={"TM/HM": True})
    assert w["open"] is False
    w = _water(ex, ledger(ex, badges=5))                   # no bag read at all: badge only, and it says so
    assert w["open"] is True and "not read" in w["item_check"]


def test_rod_open_from_key_items(ex):
    rod = ex.areas["route-104"]["encounters"]["old_rod"]["requires"][0]["item"]

    def mk(bag):
        return L.area_info(ex, ledger(ex), None, Rules(), area="route-104", bag=bag)["by_map"][0]["methods"]["old_rod"]

    assert mk({"Key Items": []})["open"] is False
    assert mk({"Key Items": [{"id": rod, "name": "Old Rod", "qty": 1}]})["open"] is True
    assert mk({"Key Items": "not_discovered"})["open"] is None


def test_area_info_prefers_reach_values(ex):
    out = L.area_info(ex, area="dewford-town")
    a = ex.areas["dewford-town"]
    assert out["segment_basis"] == "reach" and out["first_segment"] == a["first_segment_reach"] != 0
    m = out["by_map"][0]["methods"]
    assert m["water"]["available_from_segment"] == a["encounters"]["water"]["opens_segment_reach"]
    assert m["water"]["segment_basis"] == "reach"


def test_mcp_area_info_passes_the_live_bag(monkeypatch, ex):
    from pipeline import mcp_server as M

    monkeypatch.setattr(M, "_get_ctx", lambda: (None, "prof", None))
    monkeypatch.setattr("pipeline.state.bag.read_bag", lambda c, p, items: {"TM/HM": [], "Key Items": []})
    monkeypatch.setattr("pipeline.state.bag.pocket_flags", lambda p: {"TM/HM": True})
    kw = M._live_kwargs("area", ex, NS(map_group=0, map_num=0))
    assert kw == {"bag": {"TM/HM": [], "Key Items": []}, "bag_flags": {"TM/HM": True}}
    assert M._live_kwargs("area", ex, None) == {}
    monkeypatch.setattr("pipeline.state.bag.read_bag", lambda c, p, items: 1 / 0)
    assert M._live_kwargs("area", ex, NS()) == {}


def test_area_info_shows_the_conflict_next_to_the_segment(ex):
    out = L.area_info(ex, area="dewford-town")
    c = out["segment_conflict"]
    assert c["reach"] == out["first_segment"] and c["level"] == 0 and "no path without" in c["why"]
    assert out["by_map"][0]["methods"]["land"]["segment_conflict"]["reach"] == out["first_segment"]
    assert "segment_conflict" not in L.area_info(ex, area="route-102")


def test_area_info_gifts_say_starter_choice_and_hidden_lab_balls(ex):
    starters = L.area_info(ex, area="route-101")["gifts"]
    assert {(g["species_name"], g["choice"], g["starter"]) for g in starters} == \
        {("Treecko", True, True), ("Torchic", True, True), ("Mudkip", True, True)}
    lab = [g for g in L.area_info(ex, area="littleroot-town")["gifts"] if g["map"] == "1.4"]
    assert {g["species_name"] for g in lab} == {"Cyndaquil", "Totodile", "Chikorita"}
    assert all(g["flag"] and "hide flag" in g["note"] and "shown" not in g for g in lab)
    flag = lab[0]["flag"]
    st = NS(map_group=0, map_num=0, flags=bytes(256), flag=lambda n: n == flag)   # this ball's hide flag is set
    shown = {g["species_name"]: g["shown"] for g in L.area_info(ex, state=st, area="littleroot-town")["gifts"]
             if g["map"] == "1.4"}
    assert shown[lab[0]["species_name"]] is False and sum(shown.values()) == 2


def _area_with_trainers(tmp_path):
    import json
    files = {
        "areas": {"areas": [{"id": "route-9", "name": "Route 9", "maps": ["0.9"], "encounters": {}}]},
        "trainers": [{"id": 7, "class_name": "Youngster", "name": "Joey", "double": False,
                      "party": [{"species_name": "Rattata", "level": 5, "item_name": "Oran Berry"}]},
                     {"id": 8, "class_name": "Twins", "name": "Amy & Liv", "double": True,
                      "party": [{"species_name": "Plusle", "level": 6}, {"species_name": "Minun", "level": 6}]}],
        "script_events": [{"type": "trainer_battle", "map": "0.9", "map_name": "Route 9", "x": 4, "y": 3, "trainer": 7},
                          {"type": "trainer_battle", "map": "0.9", "map_name": "Route 9", "x": 4, "y": 3, "trainer": 7},
                          {"type": "trainer_battle", "map": "0.9", "map_name": "Route 9", "x": 9, "y": 1, "trainer": 8},
                          {"type": "trainer_battle", "map": "0.9", "map_name": "Route 9", "x": 10, "y": 1, "trainer": 8},
                          {"type": "trainer_battle", "map": "0.9", "source": "map_script", "trainer": 7},
                          {"type": "trainer_battle", "map": "0.9", "map_name": "Route 9", "source": "map_script", "trainer": 9,
                           "trainer_name": "Grunt"},
                          {"type": "trainer_battle", "map": "0.10", "x": 1, "y": 1, "trainer": 9}],
    }
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    return L.Extracted(tmp_path)


def test_area_info_shows_no_land_for_a_table_of_species_0_and_keeps_water_and_rods(tmp_path):
    import json
    tab = lambda *sp: {"slots": [{"species": s, "species_name": f"S{s}", "min": 2, "max": 3, "chance": 50} for s in sp]}  # noqa: E731
    tabs = {"land": tab(0, 0), "water": tab(7, 7), "old_rod": tab(7, 0)}
    (tmp_path / "areas.json").write_text(json.dumps({"areas": [
        {"id": "route-9", "name": "Route 9", "maps": ["0.9"], "encounters": tabs, "by_map": {"0.9": tabs}}]}))
    (tmp_path / "species.json").write_text(json.dumps({"7": {"name": "S7", "family": 7, "evolutions": []}}))
    m = L.area_info(L.Extracted(tmp_path), RunLedger(), None, Rules(), area="route-9")["by_map"][0]["methods"]
    assert sorted(m) == ["old_rod", "water"]
    assert [f["family_name"] for f in m["old_rod"]["families"]] == ["S7"]


def test_area_info_lists_trainers_and_which_are_beaten(tmp_path):
    ex = _area_with_trainers(tmp_path)
    flags = bytearray(0x700 // 8)
    n = 0x600 + 7                           # the profile's trainer base (GameState.trainer_beaten), not 0x500
    flags[n // 8] |= 1 << (n % 8)
    st = NS(map_group=0, map_num=9, flags=bytes(flags), badges=0)
    st.flag = lambda i: bool(st.flags[i // 8] >> (i % 8) & 1)
    st.trainer_beaten = lambda tid: st.flag(0x600 + tid) if (0x600 + tid) // 8 < len(st.flags) else None
    out = L.area_info(ex, None, st, Rules(), area="route-9")["trainers"]
    assert list(out) == ["Route 9"]         # grouped by map name; 0.10 is another area's map
    grunt, twins, joey = out["Route 9"]            # one row per trainer (twins: two tiles), sorted by row then column
    assert joey == {"name": "Youngster Joey", "at": [[4, 3]], "beaten": True}     # beaten: its team is history
    assert twins == {"name": "Twins Amy & Liv", "at": [[9, 1], [10, 1]], "double": True,
                     "team": ["Plusle Lv6", "Minun Lv6"], "beaten": False}
    # a map script's battle: no tile, and no trainers.json record: unknown, never guessed
    assert grunt == {"name": "Grunt", "at": [], "at_unknown": True, "team": "unknown", "beaten": False}
    no_state = L.area_info(ex, area="route-9")["trainers"]["Route 9"]
    assert len(no_state) == 3 and all("beaten" not in t and t["team"] for t in no_state)
    st.flags = b""      # flags not read: unknown, never false
    rows = L.area_info(ex, None, st, Rules(), area="route-9")["trainers"]["Route 9"]
    assert all(t["beaten"] is None and t["beaten_unknown"] == "no flags" and t["team"] for t in rows)


def test_area_info_trainers_stay_small(ex):
    import json
    led = ledger(ex)
    led.starter = sid(ex, "Mudkip")         # a run knows its starter; every rival variant is listed anyway
    n = lambda a, lg=None: sum(map(len, L.area_info(ex, lg, area=a)["trainers"].values()))      # noqa: E731
    worst = max(ex.areas, key=n)
    rows = L.area_info(ex, led, area=worst)["trainers"]
    assert n(worst, led) >= 30 and len(json.dumps(rows)) <= 105 * n(worst, led)    # was 100 before every rival variant was listed (route-110: ~104)


def _rival_rom(tmp_path):
    import json
    ev = lambda m, x, tid, **k: {"type": "trainer_battle", "map": m, "map_name": "Mt. Ash", "x": x, "y": 1,  # noqa: E731
                                  "trainer": tid, **k}
    files = {
        "areas": {"areas": [{"id": "mt-ash", "name": "Mt. Ash", "maps": ["5.1", "5.2", "5.3"], "encounters": {}}]},
        "species": {"1": {"name": "Treecko"}, "2": {"name": "Mudkip"}},
        "trainers": [{"id": i, "class_name": "Rival", "name": "Kai", "party": []} for i in (20, 21, 22, 23)],
        "bosses": {"bosses": [{"id": f"kai-{i}", "trainer": i, "name": "Kai", "class_name": "Rival", "kind": "rival",
                               "variant": {"starter": st, "player_gender": g}}
                              for i, st, g in ((20, "Treecko", "male"), (21, "Mudkip", "male"),
                                               (22, "Mudkip", "female"), (23, "Treecko", "male"))], "segments": []},
        "script_events": [ev("5.1", 2, 20), ev("5.1", 2, 21), ev("5.1", 2, 22),
                          ev("5.2", 4, None), ev("5.2", 6, None), {**ev("5.3", 1, None), "map_name": "Ash Hut"},
                          ev("5.1", 9, 23),     # a fight tagged for one starter only
                          *({**ev("5.2", None, None), "y": None, "script": sc} for sc in ("0x1", "0x2"))],
    }
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    return L.Extracted(tmp_path)


def test_area_info_trainers_name_the_map_and_list_every_rival_variant(tmp_path):
    ex = _rival_rom(tmp_path)
    out = L.area_info(ex, area="mt-ash")["trainers"]
    # two maps share the name: each key carries the "group.num" travel_to takes; a unique name stays bare
    assert sorted(out) == ["Ash Hut", "Mt. Ash (5.1)", "Mt. Ash (5.2)"]
    # no trainer id: one row per tile, and per script when there is no tile
    assert [r["at"] for r in out["Mt. Ash (5.2)"]] == [[], [], [[4, 1]], [[6, 1]]]
    tags = lambda led: [(r["at"], r["for_starter"], r["player_gender"]) for r in   # noqa: E731
                        L.area_info(ex, led, area="mt-ash")["trainers"]["Mt. Ash (5.1)"]]
    every = [([[2, 1]], "Treecko", "male"), ([[2, 1]], "Mudkip", "male"), ([[2, 1]], "Mudkip", "female"),
             ([[9, 1]], "Treecko", "male")]
    assert tags(None) == every
    led = RunLedger()
    led.starter = 2         # the run's starter changes nothing: no row dropped, none marked yours or not
    assert tags(led) == every
    rows = L.area_info(ex, led, area="mt-ash")["trainers"]["Mt. Ash (5.1)"]
    assert not any(k in r for r in rows for k in ("variant", "variant_unknown"))


def test_the_players_gender_does_not_filter_rival_rows_on_the_same_tile(tmp_path):
    from pipeline.state.reader import GameState
    ex = _rival_rom(tmp_path)
    st = lambda g: GameState(frame=0, mode="overworld", map_group=5, map_num=1, x=0, y=0, player_gender=g)  # noqa: E731
    at = lambda led, g: [(r["at"], r["player_gender"]) for r in   # noqa: E731
                         L.area_info(ex, led, st(g), area="mt-ash")["trainers"]["Mt. Ash (5.1)"]]
    # (2,1): Treecko/male 20, Mudkip/male 21, Mudkip/female 22; (9,1): Treecko/male 23, alone on its tile
    every = [([[2, 1]], "male"), ([[2, 1]], "male"), ([[2, 1]], "female"), ([[9, 1]], "male")]
    led = RunLedger()
    led.starter = 2
    for l in (None, led):
        for g in (None, "male", "female"):
            assert at(l, g) == every, (l, g)
    # boss_info: every fight of the name is listed whatever the gender or starter, with its tags
    for l in (None, led):
        for g in (None, "male", "female"):
            b = L.boss_info(ex, l, st(g), name_or_id="Kai")
            assert len(b["did_you_mean"]) == 4 and b["team_note"] == L.TEAM_NOTE and "variants_left_out" not in b
            assert [(m["id"], m["for_starter"], m["player_gender"]) for m in b["matches"]] == [
                ("kai-20", "Treecko", "male"), ("kai-21", "Mudkip", "male"), ("kai-22", "Mudkip", "female"),
                ("kai-23", "Treecko", "male")]
            assert all(m["name"] == "Kai" and m["class"] == "Rival" and m["team"] == [] for m in b["matches"])
    # a same-name boss with no tags (a dummy) lists plain, carrying no tag keys
    import json
    data = json.loads((tmp_path / "bosses.json").read_text())
    data["bosses"] = [b for b in data["bosses"] if b["id"] != "kai-22"] + [{"id": "kai-dummy", "trainer": 99, "name": "Kai"}]
    (tmp_path / "bosses.json").write_text(json.dumps(data))
    b = L.boss_info(L.Extracted(tmp_path), None, st("female"), name_or_id="Kai")
    dummy = next(m for m in b["matches"] if m["id"] == "kai-dummy")
    assert len(b["did_you_mean"]) == 4 and "for_starter" not in dummy and "player_gender" not in dummy


def test_team_note_is_in_every_boss_view_and_no_variant_key_survives(tmp_path):
    ex = _rival_rom(tmp_path)
    one = L.boss_info(ex, name_or_id="kai-21")
    assert one["team_note"] == L.TEAM_NOTE and "party list" in L.TEAM_NOTE and "not the order" in L.TEAM_NOTE
    assert (one["for_starter"], one["player_gender"]) == ("Mudkip", "male")
    many = L.boss_info(ex, name_or_id="Kai")
    assert many["team_note"] == L.TEAM_NOTE and all("team_note" not in m for m in many["matches"])

    def keys(o):
        return set(o) | set().union(*map(keys, o.values())) if isinstance(o, dict) else \
            set().union(set(), *map(keys, o)) if isinstance(o, list) else set()
    for out in (one, many, L.area_info(ex, area="mt-ash")):
        assert not keys(out) & {"variant", "variant_unknown", "variants_left_out"}


def test_team_note_in_next_boss_view_of_the_real_rom(ex):
    out = L.next_boss(ex)
    assert out["boss"]["team_note"] == L.TEAM_NOTE
    assert not {"variant", "variants_left_out"} & set(out["boss"])


@pytest.fixture(autouse=True)
def _active_run_t(monkeypatch):
    """The wiki tests' lines are mostly of run "t": it is the active run, so only other runs' lines are marked."""
    monkeypatch.setattr(L, "active_run", lambda: NS(run_id="t"))


def _wiki_rom(tmp_path, lines, boss=("norman-5", "Norman")):
    """A ROM folder with extracted/ (one area, one boss there) and, when `lines`, its wiki page for the area."""
    import json
    ext = tmp_path / "extracted"
    ext.mkdir(parents=True)
    files = {"areas": {"areas": [{"id": "route-9", "name": "Route 9", "maps": ["0.9"], "encounters": {}}]},
             "bosses": {"bosses": [{"id": boss[0], "trainer": 5, "name": boss[1], "maps": ["0.9"], "team": []}],
                        "segments": []}}
    for k, v in files.items():
        (ext / f"{k}.json").write_text(json.dumps(v))
    if lines:
        page = tmp_path / "wiki" / "wiki" / "areas" / "route-9.md"
        page.parent.mkdir(parents=True)
        page.write_text("# Route 9\n\n" + "".join(f"{ln}\n" for ln in lines))
    return L.Extracted(ext)


def test_area_info_and_boss_info_read_the_rom_wiki_back(tmp_path):
    ex = _wiki_rom(tmp_path, ["- 2026-11-21 tides-04/e000012: Q: Is the tree cuttable? A: Yes, with Cut",
                              "- 2026-11-22 t/e000040 [norman-plan]: lead the Fighting type vs NORMAN",
                              "- 2026-11-22 t/e000041 [route-9-grass] (test run): grass has no encounters",
                              "a hand-written line, not a list item"])
    assert L.wiki_lines(ex, "route-9") == [
        "2026-11-21 tides-04/e000012: Q: Is the tree cuttable? A: Yes, with Cut",
        "2026-11-22 t/e000040 [norman-plan]: lead the Fighting type vs NORMAN",
        "2026-11-22 t/e000041 [route-9-grass] (test run): grass has no encounters"]
    # the player sees short lines: the date/run/event key goes, a test run's line keeps its mark, another run's says so
    assert L.area_info(ex, area="route-9")["notes"] == [
        "Q: Is the tree cuttable? A: Yes, with Cut (from run tides-04)", "[norman-plan]: lead the Fighting type vs NORMAN",
        "[route-9-grass]: grass has no encounters (test run)"]
    assert L.boss_info(ex, name_or_id="Norman")["notes"] == ["[norman-plan]: lead the Fighting type vs NORMAN"]
    assert L.boss_info(ex, name_or_id="norman-5")["notes"] == ["[norman-plan]: lead the Fighting type vs NORMAN"]


def test_a_wiki_line_of_another_run_names_its_run(tmp_path, monkeypatch):
    ex = _wiki_rom(tmp_path, ["- 2026-11-21 tides-04/e002561: Q: Does NORMAN lead Slaking? A: yes",
                              "- 2026-11-21 tides-04/e002562 [x] (test run): a test note", "- hand-written"])
    for run, mark in (("run-x", " (from run tides-04)"), (None, " (from run tides-04)"), ("tides-04", "")):
        monkeypatch.setattr(L, "active_run", lambda run=run: run and NS(run_id=run))
        assert L.area_info(ex, area="route-9")["notes"] == [
            f"Q: Does NORMAN lead Slaking? A: yes{mark}", f"[x]: a test note (test run){mark}", "hand-written"]
        assert L.boss_info(ex, name_or_id="Norman")["notes"] == [f"Q: Does NORMAN lead Slaking? A: yes{mark}"]


def test_old_ids_from_before_the_gender_signs_still_read(tmp_path):
    """An old log's area key and an old wiki page name the area by the slug that dropped ♂/♀; they still find it."""
    import json
    ext = tmp_path / "extracted"
    ext.mkdir()
    areas = [{"id": "nidoran-m-nest", "name": "Nidoran♂ Nest", "mapsec": 5, "maps": ["0.5"], "encounters": {}},
             {"id": "nidoran-f-nest", "name": "Nidoran♀ Nest", "mapsec": 6, "maps": ["0.6"], "encounters": {}}]
    (ext / "areas.json").write_text(json.dumps({"areas": areas}))
    (ext / "bosses.json").write_text(json.dumps({"bosses": [{"id": "nidoran-m-7", "trainer": 7, "name": "Nidoran♂",
                                                             "maps": ["0.5"], "team": []}], "segments": []}))
    page = tmp_path / "wiki" / "wiki" / "areas" / "nidoran-nest.md"      # written under the old slug
    page.parent.mkdir(parents=True)
    page.write_text("# Nidoran♂ Nest\n\n- 2026-11-01 t/e000003: Q: Nidoran♂ here? A: yes\n")
    ex = L.Extracted(ext)
    # the old slug gave both "nidoran-nest"; the second (by mapsec) took "-6", as story.py did
    assert ex.old_ids == {"nidoran-nest": "nidoran-m-nest", "nidoran-nest-6": "nidoran-f-nest", "nidoran-7": "nidoran-m-7"}
    led = RunLedger()
    led.areas_used = {"nidoran-nest": "e000010", "nidoran-nest-6:water": "e000020"}     # an old log's area keys
    m, f = L.area_info(ex, led, area="nidoran-m-nest"), L.area_info(ex, led, area="nidoran-nest-6")
    assert (m["id"], m["used_by"], m["notes"]) == ("nidoran-m-nest", ["e000010"], ["Q: Nidoran♂ here? A: yes"])
    assert (f["id"], f["used_by"], "notes" in f) == ("nidoran-f-nest", ["e000020"], False)
    assert L.boss_info(ex, name_or_id="nidoran-7")["id"] == "nidoran-m-7"
    assert L.boss_info(ex, name_or_id="nidoran-m-7")["notes"] == ["Q: Nidoran♂ here? A: yes"]


def test_wiki_notes_absent_without_a_page_or_a_match(tmp_path):
    ex = _wiki_rom(tmp_path, [])
    assert L.wiki_lines(ex, "route-9") == []
    assert "notes" not in L.area_info(ex, area="route-9") and "notes" not in L.boss_info(ex, name_or_id="Norman")
    ex = _wiki_rom(tmp_path / "b", ["- 2026-11-22 t/e000040 [grass]: nothing about the leader"])
    assert "notes" not in L.boss_info(ex, name_or_id="Norman")


def test_wiki_notes_keep_the_newest_whole_lines_within_the_budget(tmp_path):
    lines = [f"- 2026-11-22 t/e{i:06d}: Q: Norman {i} {'x' * 900} A: ok" for i in range(6)]
    ex = _wiki_rom(tmp_path, lines)
    for out in (L.area_info(ex, area="route-9"), L.boss_info(ex, name_or_id="Norman")):
        assert [n.split()[2] for n in out["notes"]] == ["2", "3", "4", "5"]     # ~920 chars each: a 5th passes 4000
        assert sum(map(len, out["notes"])) <= L.WIKI_CHARS and out["notes_left_out"] == 2
        assert all(n.endswith(" A: ok") for n in out["notes"])                   # never cut
    huge = f"- 2026-11-22 t/e000009: Q: {'y' * (L.WIKI_CHARS + 10)} A: ok"
    out = L.area_info(_wiki_rom(tmp_path / "b", lines + [huge]), area="route-9")
    assert out["notes"] == [huge.split(": ", 1)[1]] and out["notes_left_out"] == 6    # the newest stays, whole


def test_test_run_answers_and_strict_keys(tmp_path):
    ex = _wiki_rom(tmp_path, ["- 2026-11-22 t/e000003 (test run): Q: which statue? A: left",
                              "- 3 Rare/Candy: in the cave",
                              "- 2026-11-22 t/e000004 [x]: real [y] (test run): words",
                              "- 2026-11-22 t/e000005 [x] (test run): a test note"])
    assert L.area_info(ex, area="route-9")["notes"] == [
        "Q: which statue? A: left (test run)", "3 Rare/Candy: in the cave", "[x]: real [y] (test run): words",
        "[x]: a test note (test run)"]


def test_boss_notes_match_whole_words(tmp_path):
    ex = _wiki_rom(tmp_path, ["- 2026-11-22 t/e000001: Q: you may run? A: no",
                              "- 2026-11-22 t/e000002 [mayday]: Mayhem ahead",
                              "- 2026-11-22 t/e000003 [may-plan]: lead Bowline",
                              "- 2026-11-22 t/e000004: Q: does MAY use Surf? A: yes"], boss=("may-12", "May"))
    assert L.boss_info(ex, name_or_id="May")["notes"] == ["[may-plan]: lead Bowline",
                                                         "Q: does MAY use Surf? A: yes"]
    ex = _wiki_rom(tmp_path / "b", ["- 2026-11-22 t/e000001: Q: Tate and Liza double? A: yes",
                                    "- 2026-11-22 t/e000002 [tate-liza-plan]: Surf both",
                                    "- 2026-11-22 t/e000003 [route]: nothing here"], boss=("tate-liza-271", "Tate&Liza"))
    assert L.boss_info(ex, name_or_id="tate-liza-271")["notes"] == ["Q: Tate and Liza double? A: yes",
                                                                   "[tate-liza-plan]: Surf both"]


def test_gender_signs_keep_nidoran_apart(ex):
    assert L.species_info(ex, name="Nidoran♂")["id"] == 32 == L.species_info(ex, name="nidoran m")["id"]
    assert L.species_info(ex, name="Nidoran♀")["id"] == 29 == L.species_info(ex, name="nidoran f")["id"]
    from pipeline.names import norm_words
    assert norm_words(" Nidoran♂ ") == "nidoran m" and norm_words("Flabébé") == "flabebe"


def test_boss_notes_any_case_but_function_words_only_as_a_name(tmp_path):
    ex = _wiki_rom(tmp_path, ["- 2026-11-22 t/e000001: beat norman with Spinda gone"])
    assert L.boss_info(ex, name_or_id="Norman")["notes"] == ["beat norman with Spinda gone"]
    ex = _wiki_rom(tmp_path / "b", ["- 2026-11-22 t/e000001: May I suggest a plan",
                                    "- 2026-11-22 t/e000002 [x]: May I? Then may we. May be",
                                    "- 2026-11-22 t/e000003: Q: May I go? A: may be",
                                    "- 2026-11-22 t/e000004: then May used Mudkip",
                                    "- 2026-11-22 t/e000005: MAY's Mudkip",
                                    "- 2026-11-22 t/e000006: Q: May's Mudkip? A: yes",
                                    "- 2026-11-22 t/e000007: Q: who leads? A: May",
                                    "- 2026-11-22 t/e000008: Q: May I go? A: no"], boss=("may-12", "May"))
    assert L.boss_info(ex, name_or_id="May")["notes"] == ["then May used Mudkip", "MAY's Mudkip",
                                                          "Q: May's Mudkip? A: yes", "Q: who leads? A: May"]


def _boat_ext(tmp_path):
    """An island (static segment 5) reached from the town by a ride whose script runs while flag 739 is clear."""
    import json
    ride = {"from": "1.0:0", "to": "1.8:0", "kind": "script_warp", "gate": "story", "at": [5, 4], "map": "1.0",
            "ride": True, "via": "Mr. Briney's boat", "var_gated": True, "var_when": [[{"flag": 739, "set": False}]]}
    files = {
        "areas": {"areas": [
            {"id": "town", "name": "Town", "maps": ["1.0"], "order": 0, "first_segment": 0, "encounters": {}},
            {"id": "isle", "name": "Isle", "maps": ["1.8"], "order": 1, "first_segment": 0, "first_segment_reach": 5,
             "segment_basis": "reach", "encounters": {}}]},
        "world_graph": {"nodes": [{"id": f"{m}:0", "map": m, "kind": "land", "tiles_count": 5} for m in ("1.0", "1.8")],
                        "edges": [ride]},
        "bosses": {"bosses": [], "segments": [{"index": i, "id": f"badge-{i + 1}", "kind": "badge"} for i in range(8)]},
    }
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    return L.Extracted(tmp_path)


def test_area_info_says_a_gated_way_reaches_the_area_now(tmp_path):
    ex = _boat_ext(tmp_path)
    st = lambda flags, flag: NS(map_group=1, map_num=0, flags=flags, flag=flag, badges=0, var=lambda n: None)
    out = L.area_info(ex, state=st(bytes(256), lambda n: False), area="isle")
    assert out["reachable_now"] == "Mr. Briney's boat, offered now (flag 739 reads clear)"
    assert out["first_segment"] == 5 and out["segment_basis"] == "reach"
    assert "reachable_now" not in L.area_info(ex, state=st(bytes(256), lambda n: n == 739), area="isle")
    assert "reachable_now" not in L.area_info(ex, state=st(b"", lambda n: None), area="isle")     # unread
    assert "reachable_now" not in L.area_info(ex, area="isle")                                    # no live state
    assert "reachable_now" not in L.area_info(ex, state=st(bytes(256), lambda n: False), area="town")


def test_reachable_now_doubts_a_ride_whose_script_checks_flags_not_known_set_and_skips_event_or_used_areas(tmp_path):
    import json
    ex = _boat_ext(tmp_path)
    g = json.loads((tmp_path / "world_graph.json").read_text())
    g["edges"][0]["checks"] = {"flags": [147, 149]}
    (tmp_path / "world_graph.json").write_text(json.dumps(g))
    ex = L.Extracted(tmp_path)
    st = NS(map_group=1, map_num=0, flags=bytes(256), flag=lambda n: n == 147, badges=0, var=lambda n: None)
    now = L.area_info(ex, state=st, area="isle")["reachable_now"]
    assert now.startswith("Mr. Briney's boat, may be offered (flag 739 reads clear): this ride may not be offered yet")
    assert "story flag 149" in now and "147" not in now
    led = RunLedger()
    led.areas_used["isle"] = "e5"
    assert "reachable_now" not in L.area_info(ex, ledger=led, state=st, area="isle")
    a = json.loads((tmp_path / "areas.json").read_text())
    a["areas"][1]["event"] = True
    (tmp_path / "areas.json").write_text(json.dumps(a))
    assert "reachable_now" not in L.area_info(L.Extracted(tmp_path), state=st, area="isle")


def test_unusable_warnings_follow_the_gift_rule():
    led = RunLedger()
    led.unusable.add(2)
    state = NS(party=[NS(personality=2, species=10, nickname="Gale")])
    names = NS(species={})
    assert L.unusable_warnings(names, led, state, Rules())[0].startswith("Gale is an unusable gift")
    assert L.unusable_warnings(names, led, state, Rules(static_and_gift_count=False)) == []


# -- D-289: a name gives every team sheet of its upcoming fight -----------------------------------
def _fights_rom(tmp_path):
    import json
    mon = lambda s: {"species": 1, "species_name": s, "level": 5}  # noqa: E731
    sheet = lambda i, name, seg, st=None, cls="Rival", maps=(): {  # noqa: E731
        "id": f"{name.lower()}-{i}", "trainer": i, "name": name, "class_name": cls, "segment": seg,
        "kind": "rival" if cls == "Rival" else "gym", "maps": list(maps), "team": [mon(f"S{i}")],
        **({"variant": {"starter": st}} if st else {})}
    files = {"species": {"1": {"name": "Treecko"}, "2": {"name": "Mudkip"}}, "trainers": [],
             "bosses": {"segments": [{"id": f"badge-{n}", "kind": "badge", "badge": n, "cap": 10 * n,
                                      "boss": f"leader-{n}"} for n in (1, 2, 3)],
                        "bosses": [sheet(1, "Leader", "badge-1", cls="Leader"),
                                   sheet(2, "Leader", "badge-2", cls="Leader"),
                                   sheet(3, "Leader", "badge-3", cls="Leader"),
                                   sheet(10, "Kai", "badge-1", "Treecko", maps=["1.1"]),
                                   sheet(11, "Kai", "badge-1", "Mudkip", maps=["1.1"]),
                                   sheet(14, "Kai", "badge-1", "Treecko", maps=["1.2"]),   # same segment, 2nd fight
                                   sheet(15, "Kai", "badge-1", "Mudkip", maps=["1.2"]),
                                   sheet(12, "Kai", "badge-3", "Treecko"), sheet(13, "Kai", "badge-3", "Mudkip"),
                                   sheet(20, "Gym", "badge-2", cls="Leader"), sheet(21, "Gym", None, cls="Leader"),
                                   sheet(30, "Duo", "badge-2", cls="Leader"),
                                   sheet(31, "Duo", "badge-2", cls="Leader")]}}
    files["bosses"]["segments"][1]["boss"] = "duo-30"
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    return L.Extracted(tmp_path)


def test_boss_views_of_a_run_whose_trainers_use_no_items(tmp_path):
    import json
    _fights_rom(tmp_path)
    (tmp_path / "trainers.json").write_text(json.dumps([
        {"id": i, "name": n, "items": [{"item": 21, "item_name": "Hyper Potion"}],
         "party": [{"species": 1, "species_name": "Treecko", "level": 5}]}
        for i, n in ((1, "Leader"), (10, "Kai"), (11, "Kai"), (30, "Duo"), (31, "Duo"), (99, "Ed"))]))
    ex = L.Extracted(tmp_path)

    def views(rules):
        single = L.next_boss(ex, None, NS(badges=0), rules)["boss"]
        double = L.next_boss(ex, None, NS(badges=1), rules)["boss"]["sheets"]
        kai = L.boss_info(ex, None, None, rules, name_or_id="Kai")["sheets"]
        ids = [L.boss_info(ex, None, None, rules, name_or_id=i) for i in ("kai-10", "KAI 10", "Ed")]   # Ed: no boss
        assert len(double) == len(kai) == 2
        return [single, *double, *kai, *ids]
    for rules in (None, Rules()):
        assert all(v["items"] == ["Hyper Potion"] and "items_note" not in v for v in views(rules))
    for v in views(Rules.from_dict({"battle": {"trainer_items": False}})):
        assert v["items"] == [] and "no bag items" in v["items_note"], v["id"]


def test_boss_info_name_gives_every_sheet_of_the_upcoming_fight(tmp_path):
    ex = _fights_rom(tmp_path)
    out = L.boss_info(ex, name_or_id="Kai")                     # no run: the earliest fight, both its sheets in full
    assert out["segment"] == "badge-1" and [s["id"] for s in out["sheets"]] == ["kai-10", "kai-11"]
    assert all(s["team"] for s in out["sheets"]) and "player's call" in out["note"] and "team" not in out
    assert [(t["id"], t["segment"], t["what"]) for t in out["other_teams"]] == [
        (f"kai-{i}", s, "later fight") for i, s in ((14, "badge-1"), (15, "badge-1"), (12, "badge-3"), (13, "badge-3"))]
    one = NS(badges=1)                              # no run log: the fights behind the badge count are skipped
    assert [s["id"] for s in L.boss_info(ex, None, one, Rules(), name_or_id="Kai")["sheets"]] == ["kai-12", "kai-13"]
    led = RunLedger()
    led.badges = 1                                  # a run log: wins alone decide (none yet: the first fight)
    assert L.boss_info(ex, led, None, Rules(), name_or_id="Kai")["sheets"][0]["id"] == "kai-10"
    led.trainer_battles = [(0, "RIVAL KAI", "won", None)]         # the first badge-1 fight beaten: the second one
    assert [s["id"] for s in L.boss_info(ex, led, None, Rules(), name_or_id="Kai")["sheets"]] == ["kai-14", "kai-15"]
    led.trainer_battles *= 2                                      # both badge-1 fights beaten: badge-3
    assert L.boss_info(ex, led, None, Rules(), name_or_id="Kai")["segment"] == "badge-3"
    led.trainer_battles = [(0, "RIVAL KAI", "lost", None)]        # lost: still upcoming
    assert L.boss_info(ex, led, None, Rules(), name_or_id="Kai")["segment"] == "badge-1"
    led.trainer_battles = [(0, "RIVAL KAI", "won", None), (3, "RIVAL KAI", "won", None), (3, "RIVAL KAI", "won", None)]
    gone = L.boss_info(ex, led, None, Rules(), name_or_id="Kai")
    assert "sheets" not in gone and "team" not in gone and len(gone["other_teams"]) == 6 and "behind" in gone["note"]


def test_boss_info_id_in_another_spelling_is_that_sheet_even_behind_the_run(ex):
    led = ledger(ex, badges=5)
    led.trainer_battles = [(0, "LEADER ROXANNE", "won", None)]
    assert "behind" in L.boss_info(ex, led, None, Rules(), name_or_id="Roxanne")["note"]
    for q, want in (("ROXANNE-265", "roxanne-265"), ("Roxanne-265", "roxanne-265"), ("MAY-529", "may-529"),
                    ("may 529", "may-529")):
        name = next(b["name"] for b in ex.bosses if b["id"] == want)
        rest = [b["id"] for b in ex.bosses if b["name"] == name and b["id"] != want]
        out = L.boss_info(ex, led, None, Rules(), name_or_id=q)
        assert out["id"] == want and out["team"] and [t["id"] for t in out.get("other_teams", ())] == rest, q
        out = L.boss_info(ex, None, NS(badges=5), Rules(), name_or_id=q)      # no run log, badge-1 behind
        assert out["id"] == want and out["team"] and [t["id"] for t in out.get("other_teams", ())] == rest, q


def test_boss_info_rival_follows_the_runs_wins_not_its_extracted_segment(ex):
    """odyssey-01's May wins came at 0, 1, 2 and 5 badges; her extracted segments are badge-1 (twice), 3, 5 and 7."""
    led = ledger(ex)
    steps = [(0, ["Route 103"]), (1, ["Rustboro City", "Route 104"]), (2, ["Route 110"]), (5, ["Route 119"]),
             (5, ["Lilycove City"])]
    for won, (badges, maps) in enumerate(steps):
        led.badges = badges                         # this badge count, before this fight
        out = L.boss_info(ex, led, None, Rules(), name_or_id="May")
        assert {tuple(s["maps"]) for s in out["sheets"]} == {tuple(maps)}, (won, badges)
        led.trainer_battles.append((badges, "PKMN TRAINER MAY", "won", None))
    led.trainer_battles += [(3, "Magma Admin Tabitha", "won", 322), (3, "Magma Leader Maxie", "won", 262),
                            (5, "Aqua Admin Shelly", "won", 272), (5, "Leader Winona", "won", 22)]
    led.badges = 6
    got = {n: L.boss_info(ex, led, None, Rules(), name_or_id=n) for n in ("Winona", "Shelly", "Maxie", "Tabitha")}
    assert "behind" in got["Winona"]["note"]
    assert (got["Shelly"]["id"], got["Maxie"]["id"], got["Tabitha"]["id"]) == ("shelly-33", "maxie-601", "tabitha-732")


def test_boss_info_gym_name_flat_with_rematch_ids_and_id_lookup_unchanged(tmp_path):
    ex = _fights_rom(tmp_path)
    out = L.boss_info(ex, name_or_id="Gym")
    assert out["id"] == "gym-20" and out["team"] and [t["id"] for t in out["other_teams"]] == ["gym-21"]
    one = L.boss_info(ex, name_or_id="kai-13")
    assert one["id"] == "kai-13" and one["team"] and "sheets" not in one
    assert {t["id"]: t["what"] for t in one["other_teams"]} == {
        "kai-12": "same fight", **{f"kai-{i}": "another fight" for i in (10, 11, 14, 15)}}


def test_next_boss_shows_every_sheet_of_the_segment_fight(tmp_path):
    ex = _fights_rom(tmp_path)
    led = RunLedger()
    led.badges = 1
    out = L.next_boss(ex, led, None, Rules())
    assert out["segment"] == "badge-2" and [s["id"] for s in out["boss"]["sheets"]] == ["duo-30", "duo-31"]
    assert L.next_boss(ex, RunLedger(), None, Rules())["boss"]["id"] == "leader-1"     # one sheet: flat as before


def test_item_info_takes_each_ball_s_gen(ex, monkeypatch):
    """Quick Ball x4 at B_QUICK_BALL_MODIFIER GEN_3, x5 at GEN_5+ (hns src/battle_script_commands.c:10700); item_info
    and the MCP tool read the ROM's ball_gens as catch_options does (fix round 1, D-533)."""
    assert L.item_info(ex, name="Quick Ball", gen=9)["ball"]["modifier_when"] == 5
    q = L.item_info(ex, name="Quick Ball", gen=9, ball_gens={"quickball": 3})["ball"]
    assert (q["modifier_when"], q["gen"]) == (4, 3)
    from pipeline import mcp_server as M
    monkeypatch.setenv("NUZ_ROM_ID", "seaglass-3.0-b9f4d332")
    monkeypatch.setattr("pipeline.run.context.active_run", lambda: None)
    monkeypatch.setattr(M, "_get_ctx", lambda: (_ for _ in ()).throw(M.ProfileError("no emulator")))
    monkeypatch.setattr("pipeline.battle.mechanics.rules_for",
                        lambda p: {"gen": 9, "assumed": False, "ball_gens": {"quickball": 3}})
    M._ctx.pop("lookup_ex", None)
    assert M.item_info("Quick Ball")["ball"]["modifier_when"] == 4


def test_area_info_names_a_rom_s_method_note():
    """D-538: H&S anchors.json `method_notes`: its rock_smash table is also Headbutt trees' (hns
    data/scripts/field_move_scripts_hns.inc:96, :127). Seaglass has none."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "roms"
    hns = L.area_info(L.Extracted(root / "pokemon-hns-79ee6df0/extracted"), area="route-29")
    rs = [g["methods"]["rock_smash"] for g in hns["by_map"] if "rock_smash" in g["methods"]]
    assert rs and all("Headbutt" in m["rom_note"] for m in rs)
    assert all("rom_note" not in m for g in hns["by_map"] for k, m in g["methods"].items() if k != "rock_smash")
    assert L.Extracted(root / "seaglass-3.0-b9f4d332/extracted").method_notes == {}


# -- boss_info's `level_cap`: the cap in force beside the boss's own `cap` (D-539) ----------------------------------
def _free_order_rom(tmp_path):
    import json
    kinds = ["badge"] * 8 + ["elite_four", "champion"]
    segs = [{"id": f"seg-{n}", "kind": k, "cap": 10 * n, "boss": f"b-{n}", **({"badge": n} if n < 9 else {})}
            for n, k in enumerate(kinds, 1)]
    team = [{"species": 1, "species_name": "Treecko", "level": 5}]
    boss = lambda i, name, n: {"id": i, "trainer": n, "name": name, "class_name": "Boss", "kind": kinds[n - 1],  # noqa: E731
                               "segment": f"seg-{n}", "cap": 10 * n, "maps": [], "team": team}
    files = {"species": {"1": {"name": "Treecko"}},
             "trainers": [{"id": i, "name": n, "party": team} for i, n in ((99, "Ed"), (100, "Twin"), (101, "Twin"))],
             "bosses": {"segments": segs, "bosses": [boss(f"b-{n}", f"Name{n}", n) for n in range(1, 11)]
                        + [boss("kai-1", "Kai", 6), boss("kai-2", "Kai", 6)]}}
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    return L.Extracted(tmp_path)


def _with_badges(n):
    led = RunLedger()
    led.badges = n
    return led


FREE = NS(badges=[1, 2, 3, 4, 7])        # the 7th leader beaten 5th: the count alone gives leader 6's cap, 60


@pytest.mark.parametrize("q, own", [("b-6", 60), ("B 6", 60), ("Name6", 60), ("b-1", 10), ("Ed", None)])
def test_boss_info_gives_the_bosss_own_cap_and_the_one_in_force(tmp_path, q, own):
    out = L.boss_info(_free_order_rom(tmp_path), _with_badges(5), FREE, Rules(), name_or_id=q)
    assert (out["cap"], out["level_cap"]) == (own, 50) and "unknown" not in out


def test_boss_info_sheets_and_a_beaten_name_carry_level_cap_once_at_the_top(tmp_path):
    ex, led = _free_order_rom(tmp_path), _with_badges(5)
    out = L.boss_info(ex, led, FREE, Rules(), name_or_id="Kai")
    assert out["level_cap"] == 50 and [(s["cap"], "level_cap" in s) for s in out["sheets"]] == [(60, False)] * 2
    led.trainer_battles = [(4, "BOSS NAME1", "won", None)]
    gone = L.boss_info(ex, led, FREE, Rules(), name_or_id="Name1")
    assert "behind" in gone["note"] and gone["level_cap"] == 50


def test_boss_info_level_cap_without_the_badge_numbers(tmp_path):
    ex, led = _free_order_rom(tmp_path), _with_badges(5)
    assert L.boss_info(ex, led, None, Rules(), name_or_id="b-1")["level_cap"] == 60        # no emulator: the count's
    out = L.boss_info(ex, led, NS(badges=None), Rules(), name_or_id="b-1")                 # unreadable: said, no guess
    assert (out["cap"], out["level_cap"], out["unknown"]) == (10, None, ["level_cap"])


@pytest.mark.parametrize("q", ["Twin", "Nobody", "Name", "", None])
def test_boss_info_errors_carry_no_level_cap(tmp_path, q):
    out = L.boss_info(_free_order_rom(tmp_path), _with_badges(5), FREE, Rules(), name_or_id=q)
    assert "error" in out and not {"level_cap", "level_cap_lifted", "unknown"} & set(out)


def test_boss_info_has_no_level_cap_with_the_rule_off_or_without_a_run(tmp_path):
    ex, off = _free_order_rom(tmp_path), Rules.from_dict({"level_cap": {"enabled": False}})
    for out in (L.boss_info(ex, _with_badges(5), FREE, off, name_or_id="b-6"), L.boss_info(ex, name_or_id="b-6")):
        assert out["cap"] == 60 and not {"level_cap", "level_cap_lifted", "unknown"} & set(out)


def test_boss_info_level_cap_is_null_and_lifted_in_the_league(tmp_path):
    ex, led, champ = _free_order_rom(tmp_path), _with_badges(8), Rules(league_cap="champion")
    st = NS(badges=list(range(1, 9)))
    assert L.boss_info(ex, led, st, champ, name_or_id="b-9")["level_cap"] == 100       # before it: the Champion's
    led.trainer_begun = [{"badges": 8, "trainer": "BOSS NAME9", "outcome": None}]
    for s in (st, None, NS(badges=None)):
        out = L.boss_info(ex, led, s, champ, name_or_id="b-9")
        assert (out["cap"], out["level_cap"], out["level_cap_lifted"]) == (90, None, L.LIFTED) and "unknown" not in out


def test_next_boss_and_vs_party_keep_their_views(tmp_path, monkeypatch):
    from pipeline import mcp_server as M
    ex, led = _free_order_rom(tmp_path), _with_badges(5)
    nb = L.next_boss(ex, led, FREE, Rules())
    assert (nb["cap"], nb["boss"]["id"]) == (50, "b-5") and "level_cap" not in nb and "level_cap" not in nb["boss"]
    monkeypatch.setattr(M, "_lookup_env", lambda *a: (ex, led, FREE, Rules(), None, None, None))
    monkeypatch.setattr(M, "_vs_party", lambda *views: [{"matchup": v["id"]} for v in views])
    out = M.boss_info("Kai", vs_party=True)
    assert out["level_cap"] == 50 and [s["matchup"] for s in out["sheets"]] == ["kai-1", "kai-2"]
    assert not any("level_cap" in s for s in out["sheets"])
    one = M.boss_info("b-6", vs_party=True)
    assert (one["cap"], one["level_cap"], one["matchup"]) == (60, 50, "b-6")


# -- a fight's label: the game's trainer flag, then the log's trainer ids, then names --------------------------------
def test_the_trainer_flags_decide_which_fights_are_behind(tmp_path):
    ex, led = _fights_rom(tmp_path), RunLedger()
    flags = lambda *on: NS(badges=0, trainer_beaten=lambda tid: tid in on)   # noqa: E731
    out = L.boss_info(ex, led, flags(10), Rules(), name_or_id="Kai")          # one variant's flag: the fight is beaten
    assert [s["id"] for s in out["sheets"]] == ["kai-14", "kai-15"]
    assert {t["id"]: t["what"] for t in out["other_teams"]}["kai-10"] == "beaten"
    led.trainer_battles = [(0, "RIVAL KAI", "won", None)]                     # flags read unset: a name does not count
    assert L.boss_info(ex, led, flags(), Rules(), name_or_id="Kai")["sheets"][0]["id"] == "kai-10"


def test_a_won_trainer_id_marks_its_own_fight_not_the_first_of_the_name(tmp_path):
    ex, led = _fights_rom(tmp_path), RunLedger()
    led.trainer_battles = [(0, "RIVAL KAI", "won", None)]
    led.trainer_begun = [{"trainer": "RIVAL KAI", "trainer_id": 14, "outcome": "won"}]
    out = L.boss_info(ex, led, None, Rules(), name_or_id="Kai")
    assert [s["id"] for s in out["sheets"]] == ["kai-12", "kai-13"]
    said = {t["id"]: t["what"] for t in out["other_teams"]}
    assert said["kai-14"] == "beaten" and said["kai-10"] == "not beaten, though a later one is"


@pytest.mark.parametrize("name", ["???", ""])
def test_one_win_over_an_unnamed_opponent_marks_only_that_boss(tmp_path, name):
    import json
    bosses = [{"id": f"unk-{n}", "trainer": n, "name": name, "class_name": "Boss", "kind": "gym",
               "segment": f"badge-{n}", "maps": [], "team": []} for n in (1, 2)]
    (tmp_path / "bosses.json").write_text(json.dumps({"segments": [{"id": f"badge-{n}", "badge": n} for n in (1, 2)],
                                                      "bosses": bosses}))
    led = RunLedger()
    led.trainer_battles = [(0, f"Boss {name}", "won", None)]
    led.trainer_begun = [{"trainer": f"Boss {name}", "trainer_id": 1, "outcome": "won"}]
    out = L.boss_info(L.Extracted(tmp_path), led, None, Rules(), name_or_id="unk-1")
    assert [(t["id"], t["what"]) for t in out["other_teams"]] == [("unk-2", "upcoming fight")]


@pytest.mark.parametrize("name", ["", "???"])
def test_a_rival_with_no_name_is_called_rival_and_found_by_it(tmp_path, name):
    import json
    b = lambda i, kind: {"id": f"b-{i}", "trainer": i, "name": name, "class_name": "Pkmn Trainer", "kind": kind,  # noqa: E731
                         "segment": "badge-1", "maps": [f"1.{i}"], "team": []}
    (tmp_path / "bosses.json").write_text(json.dumps({"segments": [], "bosses": [b(1, "rival"), b(2, "gym")]}))
    ex = L.Extracted(tmp_path)
    assert [x["name"] for x in ex.bosses] == ["Rival", name]
    assert L.boss_info(ex, name_or_id="Rival")["id"] == "b-1"


# -- fights started by a step trigger ------------------------------------------------------------------------------
def test_step_trigger_tiles_are_all_in_boss_info_and_once_per_area_in_area_info(tmp_path):
    import json
    ex = _rival_rom(tmp_path)
    ev = json.loads((tmp_path / "script_events.json").read_text())
    for e in ev:
        if e["map"] == "5.1" and e["trainer"] in (20, 21, 22):     # three variants on one tile, all triggered
            e["source"] = "coord"
    (tmp_path / "script_events.json").write_text(json.dumps(ev))
    (tmp_path / "triggers.json").write_text(json.dumps(
        {"5.1": [{"at": [x, 1], "battle": {"trainers": [[20, 21, 22]]}} for x in (2, 3)]
         + [{"at": [8, 8]}]}))
    ex = L.Extracted(tmp_path)
    at = L.boss_info(ex, name_or_id="kai-20")["at"]
    assert [(a["x"], a["y"], a.get("step_trigger")) for a in at] == [(2, 1, True), (3, 1, True)]
    at = L.boss_info(ex, name_or_id="kai-23")["at"]                # an object that stands there: no step trigger
    assert [(a["x"], a.get("step_trigger")) for a in at] == [(9, None)]
    out = L.area_info(ex, area="mt-ash")
    assert out["step_triggers"] == {"Mt. Ash (5.1)": [[2, 1], [3, 1]]}
    assert not any("step_trigger" in r for rows in out["trainers"].values() for r in rows)
    (tmp_path / "triggers.json").unlink()
    assert "step_triggers" not in L.area_info(_rival_rom(tmp_path), area="mt-ash")


HNS = EXT.parent.parent / "pokemon-hns-79ee6df0" / "extracted"


@pytest.mark.skipif(not (HNS / "bosses.json").exists(), reason="extracted json not present")
def test_a_rival_the_rom_leaves_unnamed_is_matched_to_the_log_by_the_roms_text():
    hns = L.Extracted(HNS)

    def rival(*texts):
        led = RunLedger()
        led.trainer_battles = [(0, t, "won", None) for t in texts]
        return L.boss_info(hns, led, name_or_id="Rival")
    assert rival()["segment"] == rival("Pkmn Trainer Red", "Leader Falkner")["segment"] == "badge-1"
    assert rival("Pkmn Trainer ???")["segment"] == "badge-3"
    out = rival("Pkmn Trainer ???", "Pkmn Trainer")
    assert out["segment"] == "badge-4" and "beaten_unknown" not in out
    assert "beaten_unknown" in rival("Pkmn Trainer Sinis")       # maybe the name the player typed: not guessed


@pytest.mark.parametrize("rom, area, n", [("pokemon-hns-79ee6df0", "rocket-hideout", 10),
                                          ("seaglass-3.0-b9f4d332", "rustboro-city", 8)])
def test_area_info_lists_every_tile_that_starts_a_battle(rom, area, n):
    ext = EXT.parent.parent / rom / "extracted"
    if not (ext / "triggers.json").exists():
        pytest.skip("extracted json not present")
    x = L.Extracted(ext)
    out = L.area_info(x, area=area)
    want = {(m, *xy) for (m, _), tiles in x.battle_triggers.items() if m in x.areas[area]["maps"] for xy in tiles}
    assert sum(map(len, out["step_triggers"].values())) == len(want) == n
    assert not any("step_triggers" in r for rows in out["trainers"].values() for r in rows)
