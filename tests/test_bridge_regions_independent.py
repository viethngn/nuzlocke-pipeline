"""Independent tests of D-337 (regions per elevation level, waterfall descent, the "can learn" HM rule).

Written by a tester who did not write the change: an oracle of the old flood rule, a property test that the new regions
refine the old ones, the real Victory Road B2F plan through travel_to, every waterfall edge of the ROM, REGION_RULES.
"""
import json
import random
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.navigator import DELTA, enter_elevation
from pipeline.exec.travel import GateView, Nav, TravelMixin
from pipeline.rom.field_moves import field_move_rule
from pipeline.world import behaviors as B
from pipeline.world.graph import (REGION_RULES, _DIRS, _OPP, Graph, _make_world, _Regions, map_regions, map_source,
                                  regions_of, region_at)
from tests.test_travel import Sim, edge, node
from tests.test_world_graph import make_map, needs_rom, rom_graph  # noqa: F401  (rom_graph is a fixture)


# -- REGION_RULES: node ids changed on six Seaglass maps, so a graph stored with rules 7 must be refused ----------------

def test_region_rules_is_bumped_and_a_graph_stored_with_rules_7_is_stale(tmp_path):
    assert REGION_RULES >= 8, "the region rules changed (a bridge tile joins the level it was entered from): bump it"
    (tmp_path / "world_graph.json").write_text(json.dumps(
        Graph(nodes=[node("0.0", 0)], edges=[], notes={"region_rules": 7}).to_json()))
    assert Nav.load(tmp_path).stale is True


# -- an oracle of the OLD flood rule: the new regions must refine the old ones, and equal them with no 15 tile --------

def _old_regions(src):
    """{tile: root} of the pre-D-337 rule: a 15 tile joins every level (cur = 0 for a 0 or 15 tile)."""
    r = _Regions(src, {}, set(), (), ())
    parent = {t: t for t in r.kind}

    def find(t):
        while parent[t] != t:
            parent[t] = parent[parent[t]]
            t = parent[t]
        return t

    for (x, y), k in r.kind.items():
        for name in ("right", "down"):
            dx, dy, bname = _DIRS[name]
            a, b = (x, y), (x + dx, y + dy)
            if r.kind.get(b) != k:
                continue
            if k == "land":
                elev = r.world.tile(*a)[2]
                cur = 0 if elev in (0, 15) else elev
                if enter_elevation(r.world, b[0], b[1], cur) is None:
                    continue
            elif not (r.step_ok(a, bname) and r.step_ok(b, _OPP[bname])):
                continue
            if B.directionally_blocked(r.beh(*a), r.beh(*b), bname):
                continue
            parent[find(b)] = find(a)
    return {t: find(t) for t in parent}


def _random_map(rng, chars, w=9, h=7):
    return make_map("0.0", ["".join(rng.choice(chars) for _ in range(w)) for _ in range(h)])


@pytest.mark.parametrize("chars,same", [(".#^o~", True), (".#^=o~", False)])
def test_the_new_regions_refine_the_old_ones_over_random_maps(chars, same):
    rng = random.Random(337)
    for _ in range(400):
        m = _random_map(rng, chars)
        old = _old_regions(m)
        label, _ = map_regions(m)
        assert set(label) == set(old)                       # no tile gains or loses a region
        new_of = {}
        for t in label:
            for i in regions_of(label, t):
                new_of.setdefault(i, set()).add(t)
        for tiles in new_of.values():                       # one new region never spans two old ones
            assert len({old[t] for t in tiles}) == 1, (m.grid, tiles)
        if same:                                            # with no 15 tile nothing may change at all
            assert len(new_of) == len(set(old.values()))


def test_a_bridge_end_next_to_a_0_tile_merges_what_the_game_lets_a_walker_cross():
    # 4 | 15 | 0 | 3: the 0 tile resets the elevation, so a walker goes from the bridge's level 4 on to the floor 3
    label, _ = map_regions(make_map("0.0", ["^=o."]))
    assert len(set(label.values())) == 1
    # but 4 | 15 | 3 never joins (the bridge keeps 4, the floor is 3)
    label, _ = map_regions(make_map("0.0", ["^=."]))
    assert label[(0, 0)] != label[(2, 0)]


def test_walking_under_a_bridge_joins_the_floor_on_both_sides_but_not_the_deck():
    m = make_map("0.0", ["#^#", ".=.", "#^#"])           # deck column 4 over a floor row 3
    label, _ = map_regions(m)
    deck, floor = label[(1, 0)], label[(0, 1)]
    assert label[(2, 1)] == floor == region_at(label, (1, 1), 3) and deck != floor
    assert region_at(label, (1, 1), 4) == deck


# -- the real Victory Road B2F through travel_to's own planner (faked state, no emulator) -------------------------------

class _Map(Sim):
    """Sim on the real graph and the real regions of one map; field moves and walks only move the player."""

    def __init__(self, rom_graph, key, pos, elev, hm, badges=tuple(range(1, 9))):
        rom, _p, maps, g = rom_graph
        info = next(m for m in maps if f"{m.group}.{m.num}" == key)
        obstacles = {int(s["script"], 16): s["gate"] for s in g.notes["obstacle scripts"]}
        self.label, self.node_id = map_regions(map_source(rom, info), obstacles, set(), g.notes["objects moved by scripts"],
                                               g.notes["step trigger gates"])
        super().__init__(pos=pos, key=key, badges=badges, hm=hm)
        self.s.elevation = elev
        self._travel_nav = Nav(g, obstacles)
        self.world = _make_world(map_source(rom, info))
        self.log = []
        self._live_nodes = lambda s, w: None
        self._ride_plan = lambda *a, **k: None

    def _regions(self, key):
        return self.label, self.node_id

    def walk_to(self, x, y, **kw):
        self.log.append(("walk", (x, y), kw.get("swim")))
        self.s.x, self.s.y = x, y
        return {"status": "done", "reason": "reached", "steps": 3}

    def _field_move(self, move, direction, button="A"):
        self.log.append((move, direction))
        if move == "Surf":
            dx, dy = DELTA[direction]
            self.s.x, self.s.y = self.s.x + dx, self.s.y + dy
        return {"status": "done", "reason": "field_move", "steps": 2}


@needs_rom
def test_from_the_bridge_to_under_it_travel_surfs_goes_down_the_waterfall_and_lands_under_the_bridge(rom_graph):
    sim = _Map(rom_graph, "24.45", (14, 20), 4, {"Surf": True, "Waterfall": False})
    here = sim._locate(sim.s, sim.world)
    assert here == sim.node_id(region_at(sim.label, (14, 20), 4))
    assert here != sim.node_id(region_at(sim.label, (14, 20), 3))
    r = sim.travel_to([24, 45, 5, 26])
    assert (r["status"], r["reason"]) == ("done", "reached"), r
    assert [l.get("gate") for l in r["legs"]] == ["surf", "waterfall", None, None]
    assert [x[0] for x in sim.log if x[0] in ("Surf", "Waterfall")] == ["Surf"]        # no Waterfall prompt, no HM
    assert sim.interacts == [] and sim.chooses == []
    assert (sim.s.x, sim.s.y) == (5, 26)


@needs_rom
def test_climbing_the_waterfall_back_up_still_needs_the_hm_and_its_badge(rom_graph):
    top = [24, 45, 37, 1]                       # on the bridge's level, past the lake
    r = _Map(rom_graph, "24.45", (5, 26), 3, {"Surf": True, "Waterfall": False}).travel_to(top)
    assert r["status"] == "failed" and r["reason"] == "no_path" and "Waterfall needs its HM" in r["hint"]
    r = _Map(rom_graph, "24.45", (5, 26), 3, {"Surf": True, "Waterfall": True}, badges=(1, 2, 3, 4, 5)).travel_to(top)
    assert r["reason"] == "no_path" and "Waterfall needs badge 8" in r["hint"]
    sim = _Map(rom_graph, "24.45", (5, 26), 3, {"Surf": True, "Waterfall": True})
    sim.travel_to(top, max_legs=3)
    assert ("Waterfall", "up") in sim.log      # the up edge is the field move, facing north


@needs_rom
def test_a_waterfall_tile_as_target_names_a_tile_one_can_really_surf_to(rom_graph):
    sim = _Map(rom_graph, "24.45", (14, 20), 4, {"Surf": True})
    r = sim.travel_to([24, 45, 7, 12])
    assert (r["status"], r["reason"]) == ("failed", "bad_target") and sim.log == []
    near = tuple(r["nearest"])
    assert near in sim.label and sim.world.behavior(*near) != B.MB_WATERFALL
    assert B.is_water(sim.world.behavior(*near)) and abs(near[0] - 7) + abs(near[1] - 12) <= 2


@needs_rom
def test_every_waterfall_edge_pair_has_one_down_and_the_down_one_is_not_the_up_dispatch(rom_graph):
    """_do_edge: a waterfall edge whose obstacle direction is not "up" is crossed, "up" is the Waterfall field move."""
    rom, _p, maps, g = rom_graph
    pairs = {}
    for e in g.edges:
        if e["gate"] == "waterfall":
            pairs.setdefault(frozenset((e["from"], e["to"])), []).append(e)
    assert pairs
    for es in pairs.values():
        assert len(es) == 2 and sum(bool(e.get("down")) for e in es) == 1, es
        info = next(m for m in maps if f"{m.group}.{m.num}" == es[0]["map"])
        w = _make_world(map_source(rom, info))
        for e in es:
            at = tuple(e["at"])
            d = next(d for d, (dx, dy) in DELTA.items()
                     if w.in_bounds(at[0] + dx, at[1] + dy) and w.behavior(at[0] + dx, at[1] + dy) == B.MB_WATERFALL)
            assert (d == "up") == (not e.get("down")), (e, d)


# -- the "can learn" HM rule -------------------------------------------------------------------------------------------

def test_the_rule_is_can_learn_only_when_the_profile_fact_is_exactly_true():
    fm = lambda **kw: NS(mechanics={"field_moves": {"rule": "party_knows", "badges": {}, **kw}})  # noqa: E731
    assert field_move_rule(fm()) == "party_knows"
    assert field_move_rule(fm(unlearned_hm_use=False)) == "party_knows"
    assert field_move_rule(fm(unlearned_hm_use="yes")) == "party_knows"          # not a bool: not the discovery's answer
    assert field_move_rule(fm(unlearned_hm_use=True)) == "hm_can_learn"
    assert field_move_rule(NS(mechanics={"field_moves": {"unlearned_hm_use": True}})) == "hm_can_learn"   # even with no rule


@pytest.mark.parametrize("party,ls,can", [
    ([NS(is_egg=False, moves=[127], species=55)], {}, True),                    # knows it: no learnsets needed
    ([NS(is_egg=False, moves=[33], species=55)], {}, None),                     # learnsets unread: unknown, not guessed
    ([NS(is_egg=False, moves=[33], species=55)], {"55": {"tm": [127]}}, True),
    ([NS(is_egg=False, moves=[33], species=55)], {"55": {"tm": [15]}}, False),
    ([NS(is_egg=False, moves=[33], species=55)], {"56": {"tm": [127]}}, False),
    ([NS(is_egg=True, moves=[], species=55)], {"55": {"tm": [127]}}, False),     # an egg can not use a field move
    ([], {"55": {"tm": [127]}}, None),                                           # party unread
])
def test_the_gate_view_can_learn_matrix(monkeypatch, party, ls, can):
    import pipeline.state.bag as bag
    sim = Sim(pos=(0, 0))
    sim.profile = NS(mechanics={"field_moves": {"rule": "hm_in_bag", "badges": {"Waterfall": 8}, "unlearned_hm_use": True}})
    sim._item_table = lambda: {300: {"id": 300, "name": "HM07", "pocket": "TM/HM", "tm_move_name": "Waterfall", "tm_move": 127}}
    monkeypatch.setattr(bag, "read_bag", lambda c, p, i: {"TM/HM": [{"id": 300}]})
    monkeypatch.setattr(bag, "pocket_flags", lambda p: {})
    sim._fly_learnsets = lambda: ls
    st = sim._state()
    st.party = party
    g = TravelMixin._gate_view(sim, st)
    assert g.rule == "hm_can_learn" and g.hm["Waterfall"] is True
    assert g.party_can.get("Waterfall") is can
    e = edge("0.0:1", "0.0:0", "gate", "waterfall", at=(2, 4))
    g.badges = {8}
    ok, why = g.check(e)
    assert ok is bool(can) and (ok or ("unknown" in why) == (can is None)), why
