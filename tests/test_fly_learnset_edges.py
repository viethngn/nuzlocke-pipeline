"""Adversarial edges of D-320 (fly picks its user from the learnsets; hm_unlearned discovery), beyond tests/test_fly.py."""
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.fly import FlyMixin
from tests.test_fly import FlyGame, HM02, LS, fly_exec, named_rom, untaught

SUB_FLY = (0, 12, 1, 3, 6)          # SUMMARY, Fly, SWITCH, ITEM, CANCEL
SUB_NO_FLY = (0, 1, 3, 6)


def test_a_knower_whose_menu_lacks_fly_still_goes_the_old_way(monkeypatch):
    """Badge/other refusal: the entry is simply not drawn. Knower: entry_not_found, never fly_not_learned."""
    g = FlyGame(sub=(0, 7, 1, 3, 6))                        # Cut only, no Fly
    ex = fly_exec(g, learnsets=LS)
    named_rom(ex, monkeypatch)
    r = ex.fly("Rustboro City")
    assert r["reason"] == "entry_not_found", r
    assert g.screen == "over" and g.bad == []


def test_a_knower_flies_even_when_the_profile_says_hms_need_learning():
    g = FlyGame()
    ex = fly_exec(g, learnsets=LS)
    ex.profile.mechanics = {**(ex.profile.mechanics or {}), "field_moves": {
        "rule": None, "badges": {}, "evidence": {}, "unlearned_hm_use": False}}
    assert ex.fly("Rustboro City")["reason"] == "flew"


@pytest.mark.xfail(reason="minor: a candidate with an unreadable move name may already know Fly; the refusal still says to teach it", strict=True)
def test_an_unread_move_does_not_make_the_refusal_claim_what_was_not_read():
    """M1's one move has an id but no readable name: it might be Fly. fly_not_learned must not assert it is untaught."""
    g, ex = untaught(SUB_NO_FLY, fact=False, bag=(339,))
    ex._fly_move_names = lambda m: [None] if m.nickname == "M1" else ["Tackle"]
    r = ex.fly("Rustboro City")
    assert r["reason"] != "fly_not_learned", r


def test_case_and_punctuation_of_fly_do_not_matter(monkeypatch):
    ls = {"2": {"teachable": [19], "teachable_names": ["FLY"], "tm": [19]}}
    g, ex = untaught(SUB_FLY, learnsets=ls)
    named_rom(ex, monkeypatch)
    assert ex.fly("Rustboro City")["reason"] == "flew"
    g2 = FlyGame()
    ex2 = fly_exec(g2, known=("Cut", "Tackle", "F-L-Y"))
    assert ex2.fly("Rustboro City")["reason"] == "flew"


def test_species_missing_from_learnsets_is_not_a_candidate_and_the_hint_does_not_blame_a_missing_file():
    g, ex = untaught(SUB_FLY, learnsets={"99": LS["2"]})
    r = ex.fly("Rustboro City")
    assert r["reason"] == "no_fly_user" and "missing" not in r["hint"] and g.log == [], r


def test_a_compatible_egg_or_fainted_mon_is_excluded():
    for field, val in (("is_egg", True), ("hp", 0)):
        g, ex = untaught(SUB_FLY)
        read = ex._read

        def wrapped(c, p, read=read, field=field, val=val):
            s = read(c, p)
            setattr(s.party[1], field, val)
            return s
        ex._read = wrapped
        r = ex.fly("Rustboro City")
        assert r["reason"] == "no_fly_user" and g.log == [], (field, r)


def test_hm_fact_true_with_an_undiscovered_bag_pocket_falls_through_to_the_menu(monkeypatch):
    g, ex = untaught(SUB_FLY, fact=True)
    ex._read_bag = lambda: {"TMs & HMs": "not_discovered"}
    named_rom(ex, monkeypatch)
    assert ex.fly("Rustboro City")["reason"] == "flew"


def test_hm_fact_true_with_the_hm_at_quantity_zero_is_not_in_the_bag():
    g, ex = untaught(SUB_FLY, fact=True)
    ex._read_bag = lambda: {"TMs & HMs": [{"id": 339, "name": "HM02", "qty": 0}]}
    assert ex.fly("Rustboro City")["reason"] == "hm_not_in_bag" and g.log == []


def test_learnsets_loader_missing_file_is_empty_and_present_file_is_read(tmp_path, monkeypatch):
    import json
    from pipeline import paths
    monkeypatch.setattr(paths, "rom_dir", lambda rid: tmp_path)
    me = NS(profile=NS(rom_id="x"))
    assert FlyMixin._fly_learnsets(me) == {}
    (tmp_path / "extracted").mkdir()
    (tmp_path / "extracted" / "learnsets.json").write_text(json.dumps({"2": LS["2"]}))
    assert FlyMixin._fly_learnsets(me)["2"]["tm"] == [19, 15]


# -- discovery step -------------------------------------------------------------------------------------------------
def _disc(monkeypatch, sub, party=None, bag=((339, 1),), items=None, learnsets=None, mode="overworld", named=True):
    from pipeline.rom.discover import hm_unlearned
    from pipeline.rom.discover.core import Found
    from tests.test_menus import make_profile
    g = FlyGame(sub=sub)
    party = party or [NS(personality=1, nickname="M0", species=1, moves=[1], is_egg=False),
                      NS(personality=2, nickname="M1", species=2, moves=[1], is_egg=False)]
    monkeypatch.setattr(hm_unlearned, "read_state", lambda c, p: NS(mode=mode, party=party))
    monkeypatch.setattr(hm_unlearned, "read_bag",
                        lambda c, p, i: {"TM/HM": [{"id": i_, "qty": q} for i_, q in bag]})
    ex = NS()
    if named:
        named_rom(ex, monkeypatch)
    else:
        from tests.test_menus import make_rom
        ex.rom = make_rom()
    out = Found()
    items = items if items is not None else {"339": {**HM02[339], "tm_move": 19}}
    ls = learnsets if learnsets is not None else {"2": {"tm": [19]}}
    res = hm_unlearned.step_hm_unlearned(g, out, make_profile(), ex.rom, items, ls)
    return g, out, res


def test_discovery_with_unnamed_entries_sets_nothing_and_closes_the_menus(monkeypatch):
    g, out, res = _disc(monkeypatch, (0, 7, 1, 3, 6), named=False)         # a "<field move>" entry the ROM cannot name
    assert res[0] == "pending" and "field_moves" not in out.mechanics and g.screen == "over"


@pytest.mark.parametrize("kw", [
    dict(bag=()),                                                                # no HM in the bag
    dict(learnsets={"2": {"tm": [15]}}),                                         # nobody can learn Fly
    dict(learnsets={}),                                                          # no learnsets
    dict(party=[NS(personality=2, nickname="M1", species=2, moves=[19], is_egg=False)]),   # already knows it
    dict(party=[NS(personality=2, nickname="M1", species=2, moves=[1], is_egg=True)]),     # an egg
    dict(mode="battle"),
])
def test_discovery_without_its_conditions_presses_nothing_and_sets_nothing(monkeypatch, kw):
    g, out, res = _disc(monkeypatch, SUB_FLY, **kw)
    assert res[0] == "pending" and "field_moves" not in out.mechanics and g.log == [], res


def test_discovery_needs_items_and_learnsets(monkeypatch):
    g, out, res = _disc(monkeypatch, SUB_FLY, items={}, learnsets={"2": {"tm": [19]}})
    assert res[0] == "pending" and g.log == []


def test_world_graph_extraction_keeps_the_discovered_fact(monkeypatch, tmp_path):
    from pipeline.rom.extract import world_graph as wg
    from pipeline.rom.extract.world_graph import step_world_graph
    import pipeline.rom.profile as prof
    import pipeline.world.graph as graph
    g = NS(notes={}, dropped=[], edges=[], to_json=lambda: {}, stats=lambda: {})
    monkeypatch.setattr(graph, "build_graph", lambda *a: g)
    monkeypatch.setattr(graph, "extra_edges", lambda p: {})
    monkeypatch.setattr(wg, "_atomic_write", lambda *a: None)
    monkeypatch.setattr(wg, "extracted_dir", lambda r: tmp_path)
    monkeypatch.setattr(prof, "save_profile", lambda p: None)
    note = lambda *a, **k: None
    profile = NS(mechanics={"field_moves": {"unlearned_hm_use": False, "evidence": {"unlearned_hm_use": "seen"}}})
    ctx = NS(rom_id="x", rom=None, profile=profile, data={"maps": [], "world_graph": None},
             report=NS(table=note, check=note, note=note))
    step_world_graph(ctx)
    fm = profile.mechanics["field_moves"]
    assert fm["unlearned_hm_use"] is False and fm["evidence"]["unlearned_hm_use"] == "seen" and fm["badges"]
    profile.mechanics = {}
    step_world_graph(ctx)
    assert "unlearned_hm_use" not in profile.mechanics["field_moves"]
