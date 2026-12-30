import json
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.navigator import map_var
from pipeline.exec.travel import GateView, Nav, TravelMixin
from pipeline.state.reader import GameState, Obj
from pipeline.world.graph import Graph


def node(map_, i, kind="land"):
    return {"id": f"{map_}:{i}", "map": map_, "tiles_count": 9, "kind": kind, "sample_tile": [0, 0]}


def edge(frm, to, kind, gate=None, at=(0, 0)):
    return {"from": frm, "to": to, "kind": kind, "gate": gate, "at": list(at), "map": frm.split(":")[0]}


# map 0.0: land 0:0, water 0:1, land 0:2 (behind a tree).  0.1 is a building.  0.3 is a route east.
GRAPH = Graph(
    nodes=[node("0.0", 0), node("0.0", 1, "water"), node("0.0", 2), node("0.1", 0), node("0.3", 0),
           node("0.4", 0), node("0.4", 1)],
    edges=[edge("0.0:0", "0.1:0", "warp", at=(3, 3)), edge("0.1:0", "0.0:0", "warp", at=(1, 1)),
           edge("0.0:0", "0.3:0", "connection", at=(7, 2)),
           edge("0.0:0", "0.0:2", "gate", "cut", at=(5, 5)),
           edge("0.0:0", "0.0:1", "gate", "surf", at=(2, 0)),
           edge("0.0:1", "0.0:0", "gate", None, at=(2, 1)),
           edge("0.3:0", "0.4:0", "warp", at=(1, 1)),
           edge("0.4:0", "0.4:1", "gate", "strength", at=(2, 2)),
           edge("0.0:2", "0.4:1", "warp", at=(6, 6))],
)
NAMES = {"0.0": "Oldale Town", "0.1": "Oldale Town", "0.3": "Route 9", "0.4": "Cave"}
AREAS = {"oldale-town": {"id": "oldale-town", "name": "Oldale Town", "maps": ["0.0", "0.1"]}}
LABELS = {  # per map: {(x, y): region}
    "0.0": {(0, 0): 0, (1, 0): 0, (2, 0): 0, (3, 3): 0, (5, 5): 0, (7, 2): 0, (2, 1): 1, (2, 2): 1,
            (6, 6): 2, (6, 5): 2},
    "0.1": {(1, 1): 0, (2, 2): 0},
    "0.3": {(0, 0): 0, (1, 1): 0},
    "0.4": {(1, 1): 0, (3, 3): 1},
}


def nav():
    return Nav(GRAPH, obstacles={0xAB: "cut"}, map_names=NAMES, areas=AREAS)


class Sim(TravelMixin):
    """Scripted executor: walk_to / interact / choose are replaced by callbacks on the state."""

    def __init__(self, pos=(0, 0), key="0.0", badges=(1, 5), hm=None, flags=(), objects=()):
        g, n = key.split(".")
        self.s = GameState(frame=0, mode="overworld", map_group=int(g), map_num=int(n), x=pos[0], y=pos[1],
                           objects=list(objects), badges=list(badges), flags=b"")
        self.hm = hm if hm is not None else {"Cut": True, "Surf": True}
        self.flagset = set(flags)
        self.walks, self.interacts, self.chooses, self.confirms, self.buttons = [], [], [], [], []
        self.on_walk = None          # (sim, x, y) -> result dict | None
        self.dialog = None           # (text, is_prompt) after interact
        self.travel_calls = 0
        self._travel_nav = nav()
        self.world = NS(map=NS(objects=[NS(x=6, y=5, script=0xAB)], warps=[], connections=[NS(direction="east", group=0,
                        num=3, offset=0)], map_type=0), width=8, height=8)

    def _state(self):
        import copy
        return copy.deepcopy(self.s)

    @property
    def world_cache(self):
        return NS(get=lambda c, p, r, s: self.world)

    client = profile = rom = None
    _not_walkable, _locked, _learn_prompt_open = Executor._not_walkable, Executor._locked, Executor._learn_prompt_open

    def _regions(self, key):
        return LABELS[key], lambda i: f"{key}:{i}"

    def _gate_view(self, state):
        return GateView(set(state.badges), dict(self.hm), lambda n: n in self.flagset, var=map_var(state))

    def walk_to(self, x, y, *, avoid_grass=True, max_steps=200, swim=False, fight_trainers=False, confirm=True, detour_limit=1.5):
        self.walks.append((x, y, swim))
        self.confirms.append(confirm)
        if self.on_walk:
            r = self.on_walk(self, x, y)
            if r is not None:
                return r
        self.s.x, self.s.y = x, y
        return {"status": "done", "reason": "reached", "steps": 3}

    def interact(self, direction=None, button="A"):
        self.interacts.append(direction)
        self.buttons.append(button)
        text, prompt = self.dialog
        self.s.mode = "dialogue"
        self.s.text, self.s.prompt_open = text, prompt
        return {"status": "interrupted" if prompt else "done", "reason": "choice_prompt" if prompt else "closed",
                "steps": 2, "hint": text}

    def choose(self, option):
        self.chooses.append(option)
        self.s.mode, self.s.text, self.s.prompt_open = "overworld", "", False
        self.after_choose()
        return {"status": "done", "reason": "closed", "steps": 2}

    def after_choose(self):
        pass

    def _confirm_surf_bit(self, s):
        return {}


def warp_to(sim, key, pos):
    g, n = key.split(".")
    sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = int(g), int(n), pos[0], pos[1]
    return {"status": "done", "reason": "reached", "steps": 4, "hint": f"entered map {key}"}


def test_two_legs_across_a_warp():
    sim = Sim()

    def on_walk(sim, x, y):
        if (x, y) == (3, 3):
            return warp_to(sim, "0.1", (1, 1))
    sim.on_walk = on_walk
    r = sim.travel_to([0, 1])
    assert r["status"] == "done" and r["reason"] == "reached"
    assert sim.walks == [(3, 3, False)]
    assert [l["kind"] for l in r["legs"]] == ["warp"] and r["steps"] == 4



def test_a_world_graph_built_with_older_region_rules_refuses_every_route_and_walks_nothing(tmp_path):
    """Review of e5d6456: a stored graph's node ids no longer match the live regions once the rules change."""
    from pipeline.world.graph import REGION_RULES

    (tmp_path / "world_graph.json").write_text(json.dumps(Graph(nodes=[node("0.0", 0)], edges=[]).to_json()))
    assert Nav.load(tmp_path).stale is True
    (tmp_path / "world_graph.json").write_text(json.dumps(
        Graph(nodes=[node("0.0", 0)], edges=[], notes={"region_rules": REGION_RULES}).to_json()))
    assert Nav.load(tmp_path).stale is False
    sim = Sim()
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.1", (1, 1)) if (x, y) == (3, 3) else None
    sim._travel_nav.stale = True
    r = sim.travel_to([0, 1])
    assert (r["status"], r["reason"], r["steps"]) == ("failed", "world_graph_stale", 0) and sim.walks == []
    assert r["hint"] == "the world data was extracted before the current walk rules: re-extract it (nuz extract)"
    assert sim._routes(["0.1"], sim.s) == []
    sim._travel_nav.stale = False
    assert sim.travel_to([0, 1])["reason"] == "reached"

def test_connection_walks_to_edge_then_off_map():
    sim = Sim()

    def on_walk(sim, x, y):
        if (x, y) == (8, 2):
            return warp_to(sim, "0.3", (0, 2))
    sim.on_walk = on_walk
    r = sim.travel_to([0, 3])
    assert r["status"] == "done"
    assert sim.walks == [(7, 2, False), (8, 2, False)]


def test_a_trip_back_to_a_leg_start_stops_on_a_loop():
    sim = Sim()

    def on_walk(sim, x, y):
        if (x, y) == (8, 2):                       # the connection lands in the building instead
            return warp_to(sim, "0.1", (1, 1))
        if (sim.s.map_group, sim.s.map_num) == (0, 1):   # and its door puts you back where leg 1 began
            return warp_to(sim, "0.0", (0, 0))
    sim.on_walk = on_walk
    r = sim.travel_to([0, 3])
    assert r["status"] == "failed" and r["reason"] == "loop"
    assert len(r["loop"]) == 2 and len(r["legs"]) < 5


def test_a_leg_a_current_carried_off_its_tile_plans_on_from_where_it_settled():
    """Follow-up item 3: a walk carried on by a current is `carried`; the trip plans again from the settled tile."""
    sim = Sim()

    def on_walk(sim, x, y):
        if (x, y) == (7, 2) and not sim.walks[:-1]:
            sim.s.x, sim.s.y = 2, 0
            return {"status": "interrupted", "reason": "carried", "steps": 4, "hint": "carried"}
        if (x, y) == (8, 2):
            return warp_to(sim, "0.3", (0, 0))
    sim.on_walk = on_walk
    r = sim.travel_to([0, 3])
    assert r["status"] == "done" and sim.walks == [(7, 2, False), (7, 2, False), (8, 2, False)], (r, sim.walks)


def test_a_leg_a_current_carried_across_a_map_edge_ends_the_trip_on_the_target_map():
    """Item 317: a carry across the edge is `carried` onto the next map; on the target map the trip is reached."""
    sim = Sim()

    def on_walk(sim, x, y):
        sim.s.map_num, sim.s.x, sim.s.y = 3, 1, 1
        return {"status": "interrupted", "reason": "carried", "steps": 4, "hint": "carried on to map 0.3"}
    sim.on_walk = on_walk
    r = sim.travel_to([0, 3])
    assert (r["status"], r["reason"]) == ("done", "reached") and len(sim.walks) == 1, (r, sim.walks)


def test_a_loop_of_three_legs_is_returned_whole():
    sim = Sim()

    def on_walk(sim, x, y):
        key = (sim.s.map_group, sim.s.map_num)
        if key == (0, 0) and (x, y) == (8, 2):
            return warp_to(sim, "0.3", (0, 0))
        if key == (0, 3):                          # the warp to the cave lands in the building instead
            return warp_to(sim, "0.1", (2, 2))
        if key == (0, 1):                          # whose door puts you back where leg 1 began
            return warp_to(sim, "0.0", (0, 0))
    sim.on_walk = on_walk
    r = sim.travel_to([0, 4])
    assert r["status"] == "failed" and r["reason"] == "loop"
    assert len(r["loop"]) == 3 and r["loop"] == r["legs"][-3:]


def test_a_wrong_warp_leg_passes_from_tile_and_no_resume():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "wrong_warp", "steps": 2,
                                     "hint": "entered map 0.4", "from_tile": [3, 2]}
    r = sim.travel_to([0, 1])
    assert r["reason"] == "wrong_warp" and r["from_tile"] == [3, 2] and "resume" not in r


def test_a_blocked_leg_passes_what_is_in_the_way_and_no_resume():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "failed", "reason": "blocked", "steps": 4, "hint": "the step ...",
                                     "blocked": [[2, 0, "right"]], "moved": {"from": [0, 0], "steps": 2}}
    r = sim.travel_to([0, 1])
    assert r["reason"] == "blocked" and "resume" not in r
    assert r["blocked"] == [[2, 0, "right"]] and r["moved"] == {"from": [0, 0], "steps": 2}


def test_a_two_trainer_leg_resumes_with_fight_trainers():
    """D-179: fight_trainers=True crosses the tile, so the stop says how to resume."""
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "trainer_ahead", "steps": 2, "hint": "A and B",
                                     "double": True, "two_trainers": True}
    r = sim.travel_to([0, 1])
    assert r["double"] is True and r["two_trainers"] is True and "fight_trainers=True" in r["resume"]


def test_cross_tries_the_next_tile_only_when_nothing_was_pressed():
    def run(reason):
        sim = Sim()
        sim.on_walk = lambda sim, x, y: {"status": "failed", "reason": reason, "steps": 0 if reason == "unreachable" else 3}
        e = edge("0.0:0", "0.0:1", "gate", "surf", at=(2, 0))
        sim._cross(sim._travel_nav, e, sim._state(), sim.world, True, {"needed_legs": []}, {"leg": 1}, 0)
        return sim.walks
    assert len(run("unreachable")) == 2
    assert len(run("blocked")) == 1


def test_tile_target_walks_last_stretch():
    sim = Sim(pos=(1, 1), key="0.1")
    r = sim.travel_to([0, 1, 2, 2])
    assert r["status"] == "done" and sim.walks == [(2, 2, False)]


def test_a_bad_target_says_why_in_its_hint():
    """task-24 live, fault 18: the reason was only in `error`, the hint was empty."""
    sim = Sim(pos=(1, 1), key="0.1")
    r = sim.travel_to([0, 1, 5, 5])
    assert (r["status"], r["reason"]) == ("failed", "bad_target") and sim.walks == []
    assert r["hint"].startswith("tile (5, 5) on map 0.1 is not walkable") and r["error"]
    assert "nearest tile one can stand or surf on is (2, 2); nothing was pressed" in r["hint"] and r["nearest"] == [2, 2]
    r = sim.travel_to("Oldale Twon")
    assert r["hint"].startswith("unknown place") and "(see `did_you_mean`)" in r["hint"] and r["did_you_mean"]


def test_resume_after_battle():
    sim = Sim()

    def on_walk(sim, x, y):
        sim.s.mode = "battle"
        sim.s.x, sim.s.y = 1, 0
        return {"status": "interrupted", "reason": "battle", "steps": 1}
    sim.on_walk = on_walk
    r = sim.travel_to([0, 1])
    assert r["status"] == "interrupted" and r["reason"] == "battle" and "again" in r["resume"]
    sim.s.mode = "overworld"
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.1", (1, 1)) if (x, y) == (3, 3) else None
    r = sim.travel_to([0, 1])
    assert r["status"] == "done"
    assert sim.walks[-1] == (3, 3, False)


TREE = [Obj(5, 6, 5, 3, 0, False)]


def test_cut_answers_only_matching_prompt():
    sim = Sim(pos=(5, 5), badges=(1,), hm={"Cut": True}, objects=TREE)
    sim.dialog = ("This tree looks like it can be cut down! Would you like to use Cut?", True)
    r = sim.travel_to([0, 0, 6, 5])
    assert sim.interacts == ["right"] and sim.chooses == [0]
    assert r["status"] == "done"


def test_wrong_prompt_not_answered():
    sim = Sim(pos=(5, 5), badges=(1,), hm={"Cut": True}, objects=TREE)
    sim.dialog = ("Do you want to buy a Pokeblock?", True)
    r = sim.travel_to([0, 0, 6, 5])
    assert r["status"] == "interrupted" and r["reason"] == "unexpected_prompt"
    assert sim.chooses == []


def test_cleared_tree_is_not_cut_again():
    sim = Sim(pos=(5, 5), badges=(1,), hm={"Cut": True}, objects=[])
    sim.dialog = ("never shown", True)
    sim.travel_to([0, 0, 6, 5])
    assert sim.interacts == [] and sim.chooses == []


def test_surf_prompt_and_swim_flag():
    sim = Sim(pos=(2, 0), badges=(5,), hm={"Surf": True})
    sim.dialog = ("The water is dyed a deep blue... Would you like to SURF?", True)
    sim.after_choose = lambda: setattr(sim.s, "x", 2) or setattr(sim.s, "y", 1)
    sim.travel_to([0, 0, 2, 2])
    assert sim.interacts == ["down"] and sim.chooses == [0]
    assert sim.walks[-1] == (2, 2, True)


def test_the_first_own_surf_confirms_the_surf_bit_once(monkeypatch):
    """A done Surf with the bit read set on water confirms it in the profile (saved once); the leg says so."""
    from pipeline.exec.field import FieldMixin
    from pipeline.rom.profile import Profile
    from pipeline.world import behaviors as B

    class SurfSim(Sim):
        _confirm_surf_bit = FieldMixin._confirm_surf_bit
        _surf_contradiction = FieldMixin._surf_contradiction

        def _is_surfing(self, s):
            return (s.x, s.y) == (2, 1)

    saves = []
    monkeypatch.setattr("pipeline.rom.profile.save_profile", lambda p: saves.append(p))
    sim = SurfSim(pos=(2, 0), badges=(5,), hm={"Surf": True})
    sim.profile = Profile("r", "s", "emerald", "expansion",
                          layouts={"PlayerAvatar": {"flags_off": 0, "surf_bit": 8, "surf_bit_confirmed": False}})
    sim.world.in_bounds = lambda x, y: True
    sim.world.behavior = lambda x, y: B.MB_OCEAN_WATER if y >= 1 else 0
    sim.world.tile_attrs = None
    sim.dialog = ("Would you like to SURF?", True)
    sim.after_choose = lambda: setattr(sim.s, "x", 2) or setattr(sim.s, "y", 1)
    r = sim.travel_to([0, 0, 2, 2])
    surf_leg = next(lg for lg in r["legs"] if lg.get("gate") == "surf")
    assert surf_leg["surf_bit_confirmed"] is True and r["surf_bit_confirmed"] is True and len(saves) == 1
    assert sim.profile.layouts["PlayerAvatar"]["surf_bit_confirmed"] is True
    assert "read set right after the tool's own Surf at 0.0 (2,1), frame 0" in \
        sim.profile.layouts["PlayerAvatar.evidence"]["surf_bit"]
    sim.s.x, sim.s.y = 2, 0         # a second surf leg: already confirmed, nothing saved or said
    r = sim.travel_to([0, 0, 2, 2])
    assert len(saves) == 1 and "surf_bit_confirmed" not in r
    assert all("surf_bit_confirmed" not in lg for lg in r["legs"])


def test_no_path_names_gates():
    sim = Sim(pos=(0, 0), badges=(), hm={"Cut": False})
    r = sim.travel_to([0, 0, 6, 5])
    assert r["status"] == "failed" and r["reason"] == "no_path"
    assert r["closed"][0]["gate"] == "cut" and "badge 1" in r["closed"][0]["why"]
    assert "cut" in r["hint"] and sim.walks == []


def test_unknown_hm_is_said_not_guessed():
    sim = Sim(pos=(0, 0), badges=(1,), hm={"Cut": None})
    r = sim.travel_to([0, 0, 6, 5])
    assert r["reason"] == "no_path" and "unknown" in r["closed"][0]["why"]


def test_strength_is_closed():
    sim = Sim(pos=(1, 1), key="0.4", badges=(1, 4, 5, 7))
    r = sim.travel_to([0, 4, 3, 3])
    assert r["reason"] == "no_path" and "routes treat it as a wall at its starting tile" in r["hint"]


# 0.5: a sea route (deep water 0.5:0); 0.6: its underwater map, one floor (0.6:0). Dive down at (1, 1), emerge at (2, 2).
DIVE_GRAPH = Graph(nodes=[node("0.5", 0, "water"), node("0.6", 0)],
                   edges=[edge("0.5:0", "0.6:0", "gate", "dive", at=(1, 1)),
                          edge("0.6:0", "0.5:0", "gate", "dive", at=(2, 2))])
DIVE_LABELS = {"0.5": {(0, 0): 0, (1, 1): 0, (2, 2): 0}, "0.6": {(0, 0): 0, (1, 1): 0, (2, 2): 0}}


def dive_sim(pos=(0, 0), key="0.5", badges=(7,), hm=None):
    sim = Sim(pos=pos, key=key, badges=badges, hm={"Dive": True} if hm is None else hm)
    sim._travel_nav = Nav(DIVE_GRAPH, map_names={"0.5": "Route 124", "0.6": "Underwater"})
    sim._regions = lambda k: (DIVE_LABELS[k], lambda i: f"{k}:{i}")
    sim._poll_map_change = lambda pm: sim._state()
    return sim


def test_a_dive_leg_walks_onto_the_dive_tile_presses_a_there_and_answers_only_the_dive_prompt():
    sim = dive_sim()
    sim.dialog = ("The sea is deep here. Would you like to use DIVE?", True)
    sim.after_choose = lambda: warp_to(sim, "0.6", (1, 1))
    r = sim.travel_to([0, 6])
    assert (r["status"], r["reason"]) == ("done", "reached"), r
    assert sim.walks == [(1, 1, True)] and sim.interacts == [None] and sim.chooses == [0] and sim.buttons == ["A"]
    assert r["legs"][0]["gate"] == "dive" and r["legs"][0]["result"] == "done/dove"


def test_an_emerge_leg_is_a_dive_from_the_underwater_side_presses_b_and_passes_the_walks_bit_note():
    """Round 6 live F2: underwater the surfacing prompt opens on B (field_control_avatar.c TrySetupDiveEmergeScript)."""
    sim = dive_sim(key="0.6")
    sim.world.map.map_type = 5          # MAP_TYPE_UNDERWATER
    sim.dialog = ("Light is filtering down from above. Would you like to use DIVE?", True)
    sim.after_choose = lambda: warp_to(sim, "0.5", (2, 2))

    def on_walk(sim, x, y):
        sim.s.x, sim.s.y = x, y
        return {"status": "done", "reason": "reached", "steps": 2, "underwater_bit_unverified": "by the map type"}
    sim.on_walk = on_walk
    r = sim.travel_to([0, 5])
    assert (r["status"], r["reason"]) == ("done", "reached"), r
    assert sim.walks == [(2, 2, False)] and sim.interacts == [None] and sim.chooses == [0] and sim.buttons == ["B"]
    assert r["underwater_bit_unverified"] == "by the map type"


def test_a_prompt_on_the_dive_tile_that_does_not_name_dive_is_not_answered():
    sim = dive_sim()
    sim.dialog = ("Would you like to use SURF?", True)
    r = sim.travel_to([0, 6])
    assert (r["status"], r["reason"]) == ("interrupted", "unexpected_prompt") and sim.chooses == []
    assert "Would you like to use SURF?" in r["hint"]


def test_only_the_open_prompts_own_message_counts_not_earlier_pages_that_name_the_move():
    """Review of c22382d0: A on the dive tile may talk to an NPC whose earlier lines say dive, then ask anything."""
    for move_word, key, target, extra in (("dive", "0.5", [0, 6], {}),
                                          ("cut", "0.0", [0, 0, 6, 5], {"pos": (5, 5), "badges": (1,), "objects": TREE})):
        sim = dive_sim(key=key, **extra) if key == "0.5" else Sim(hm={"Cut": True}, **extra)

        def interact(direction=None, button="A", sim=sim):
            sim.interacts.append(direction)
            sim.s.mode, sim.s.text, sim.s.prompt_open = "dialogue", "Want to buy a Pokeblock?", True
            return {"status": "interrupted", "reason": "choice_prompt", "steps": 2,
                    "hint": f"I love to {move_word} here!"}
        sim.interact = interact
        r = sim.travel_to(target)
        assert (r["status"], r["reason"]) == ("interrupted", "unexpected_prompt") and sim.chooses == [], (move_word, r)
        assert f"I love to {move_word} here!" in r["hint"] and "Pokeblock" in r["hint"]


def test_a_dive_that_does_not_change_the_map_fails():
    sim = dive_sim()
    sim.dialog = ("The sea is deep here. Would you like to use DIVE?", True)
    r = sim.travel_to([0, 6])
    assert (r["status"], r["reason"]) == ("failed", "dive_no_warp") and sim.chooses == [0]


def test_dive_without_its_badge_is_no_path_naming_dive():
    sim = dive_sim(badges=(1, 5))
    r = sim.travel_to([0, 6])
    assert r["reason"] == "no_path" and r["closed"][0]["gate"] == "dive"
    assert "Dive needs badge 7" in r["closed"][0]["why"] and sim.walks == [] and sim.interacts == []
    r = dive_sim(hm={"Dive": False}).travel_to([0, 6])
    assert r["reason"] == "no_path" and "Dive needs its HM in the bag" in r["closed"][0]["why"]


def test_flag_gate_follows_the_flag():
    g = Graph(nodes=[node("0.0", 0), node("0.0", 2)], edges=[edge("0.0:0", "0.0:2", "gate", "flag_clear:77")])
    n = Nav(g)
    assert n.plan("0.0:0", {"0.0:2"}, GateView(flag=lambda k: False))["no_path"]
    assert n.plan("0.0:0", {"0.0:2"}, GateView(flag=lambda k: k == 77))["cost"] > 0



SETTERS = {"hide_flag_of": {"882": [{"map": "9.0", "local_id": 1, "at": [5, 5]}]},
           "setters": {"882": [{"map": "9.0", "source": "object", "at": [5, 5], "local_id": 1, "script": "0x08000010",
                                "how": "setflag", "needs": {"items": [], "flags": [], "var": None}}],
                       "819": [{"map": "24.0", "source": "coord", "at": [14, 18], "local_id": None, "script": "0x08000020",
                                "how": "setflag", "needs": {"items": [20], "flags": [], "var": [0x40BF, 0]}}]}}


def test_a_closed_flag_gate_names_the_object_and_what_sets_the_flag():
    e = edge("9.0:0", "9.0:1", "gate", "flag_clear:882", at=(5, 5))
    ok, why = GateView(setters=SETTERS).check(e)
    assert not ok and why == ("the object at 9.0 (5,5) (local id 1) blocks this way until flag 882 is set; "
                              "flag 882 is set by talking to object 1 at 9.0 (5,5)")
    why = GateView(setters=SETTERS).check(edge("0.0:0", "0.0:1", "gate", "flag_clear:819"))[1]
    assert why.endswith("flag 819 is set by stepping on (14,18) of 24.0 while var 0x40BF is 0 (with item 20 in the bag)")
    why = GateView(setters=SETTERS).check(edge("0.0:0", "0.0:1", "gate", "flag_clear:5"))[1]
    assert why.endswith("; no setter found in the scripts read (code, a special or a command the reader cannot follow "
                        "may set it)")
    seen = dict(SETTERS, hide_flag_of={"5": [{"map": "3.1", "local_id": 2, "at": [1, 1]}]},
                unknown=[{"map": "3.1", "source": "map_script", "how": "removeobject", "object": "var 0x800F",
                          "on_map": "3.1"}])
    assert GateView(setters=seen).check(edge("3.1:0", "3.1:1", "gate", "flag_clear:5"))[1].endswith(
        "; a script of 3.1 removes an object it names by a variable (maybe this one): a setter was seen but could not "
        "be read fully")
    assert GateView().check(edge("0.0:0", "0.0:1", "gate", "flag_clear:5"))[1] == (
        "story flag 5 not set yet (an NPC or object still blocks the way)")      # no flag_setters.json: today's text
    four = {"setters": {"7": [dict(SETTERS["setters"]["882"][0], local_id=i) for i in range(5)]}}
    assert GateView(setters=four).check(edge("0.0:0", "0.0:1", "gate", "flag_clear:7"))[1].endswith(" and 2 more")


def test_nav_load_reads_the_flag_setters(tmp_path):
    (tmp_path / "world_graph.json").write_text(json.dumps(Graph(nodes=[node("0.0", 0)], edges=[]).to_json()))
    assert Nav.load(tmp_path).flag_setters == {}
    (tmp_path / "flag_setters.json").write_text(json.dumps(SETTERS))
    assert Nav.load(tmp_path).flag_setters == SETTERS

def test_an_item_gate_opens_with_the_item_in_the_key_items_pocket():
    e = edge("0.26:0", "0.26:1", "gate", "item:266", at=(12, 62))
    assert GateView(key_items={266}).check(e) == (True, None)
    assert GateView(key_items=set(), item_names={266: "Go-Goggles"}).check(e) == (
        False, "a step trigger past (12, 62) of map 0.26 turns you back unless you carry Go-Goggles")
    assert GateView().check(e) == (False, "a step trigger past (12, 62) of map 0.26 needs item 266: the bag is unread")


def test_an_item_ball_gate_opens_once_its_flag_is_set():
    e = edge("0.0:0", "0.0:2", "gate", "item_ball:1039", at=(4, 2))
    ok, why = GateView(flag=lambda k: False).check(e)
    assert not ok and why == "an item ball at (4, 2) of map 0.0 is in the way: pick it up with interact"
    assert GateView(flag=lambda k: k == 1039).check(e) == (True, None)


@pytest.mark.parametrize("target,maps,tile", [
    ("oldale-town", {"0.0"}, None), ("Oldale Town", {"0.0"}, None), ([0, 1], {"0.1"}, None), ("Cave", {"0.4"}, None),
    ("route 9", {"0.3"}, None), ([0, 3], {"0.3"}, None), ([0, 3, 1, 1], {"0.3"}, (1, 1)), ("0.4", {"0.4"}, None)])
def test_target_forms(target, maps, tile):
    r = nav().resolve(target)
    assert r["maps"] == maps and r["tile"] == tile


def test_unknown_target_suggests():
    r = nav().resolve("Oldale Twon")
    assert "error" in r and "oldale town" in r["did_you_mean"]
    assert "error" in nav().resolve([9, 9])


def test_grass_reported():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: ({**warp_to(sim, "0.1", (1, 1)), "grass": {"avoided": False, "needed": True}}
                                     if (x, y) == (3, 3) else None)
    r = sim.travel_to([0, 1], avoid_grass=True)
    assert r["grass"] == {"avoided": False, "needed": True, "needed_legs": [1]}
    assert "leg 1" in r["hint"] and "0.0" in r["hint"]


def test_grass_a_leg_walked_makes_the_whole_trip_not_avoided_and_the_hint_names_the_leg():
    from pipeline.exec.executor import GRASS_HINT
    sim = Sim()                  # the estimate saw no grass; the walk itself did and met a wild battle
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "battle", "steps": 2, "hint": GRASS_HINT,
                                     "grass": {"avoided": False, "needed": True}}
    r = sim.travel_to([0, 1], avoid_grass=True)
    assert r["reason"] == "battle"
    assert r["grass"] == {"avoided": False, "needed": True, "needed_legs": [1]}
    assert r["hint"] != GRASS_HINT and "leg 1" in r["hint"] and "Oldale Town" in r["hint"]


def test_a_legs_own_plan_through_grass_is_not_counted_when_the_walk_went_around(monkeypatch):
    """Task 19: grass is counted from the walk itself; a second plan of the leg (here through grass) says nothing."""
    import pipeline.exec.travel as travel
    real = travel.plan_path
    monkeypatch.setattr(travel, "plan_path", lambda *a, **k: ["right"] if "avoid_grass" in k else real(*a, **k))
    sim = Sim()
    sim.world.is_grass = sim.world.in_bounds = lambda x, y: True
    sim.world.behavior = lambda x, y: 0
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.1", (1, 1)) if (x, y) == (3, 3) else None
    r = sim.travel_to([0, 1], avoid_grass=True)
    assert r["status"] == "done" and r["grass"] == {"avoided": True, "needed_legs": []} and "hint" not in r


def test_a_leg_stopped_before_unused_grass_counts_the_grass_its_walk_planned():
    """A stopped walk still carries grass.needed (walk_to plans, then stops before the first risky tile)."""
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "encounter_at_risk", "steps": 0,
                                     "hint": "no balls", "grass": {"avoided": False, "needed": True}}
    r = sim.travel_to([0, 1], avoid_grass=True)
    assert r["reason"] == "encounter_at_risk" and r["grass"]["needed_legs"] == [1]


def test_no_grass_on_the_way_is_avoided_with_no_hint():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.1", (1, 1)) if (x, y) == (3, 3) else None
    r = sim.travel_to([0, 1], avoid_grass=True)
    assert r["grass"] == {"avoided": True, "needed_legs": []} and "hint" not in r


def test_unused_grass_stops_a_leg_until_confirmed_and_its_note_reaches_the_result():
    sim = Sim()
    risk = {"status": "interrupted", "reason": "encounter_at_risk", "steps": 2,
            "hint": "this is Route 101's one encounter. At risk: the lead is hurt"}
    sim.on_walk = lambda sim, x, y: risk if not sim.confirms[-1] else None
    r = sim.travel_to([0, 1], confirm=False)
    assert r["status"] == "interrupted" and r["reason"] == "encounter_at_risk" and "Route 101" in r["hint"]
    assert "confirm=True" in r["resume"] and sim.confirms == [False]

    def on_walk(sim, x, y):
        warp_to(sim, "0.1", (1, 1))
        return {"status": "done", "reason": "reached", "steps": 4, "grass": {"avoided": False, "needed": True,
                                                                             "note": "Route 101 is unused"}}
    sim.on_walk = on_walk
    r = sim.travel_to([0, 1], confirm=True)
    assert r["status"] == "done" and r["grass"]["note"] == "leg 1: Route 101 is unused" and sim.confirms[-1] is True


def _two_leg_sim(note1, note2, risk_on=None):
    """0.0 -> 0.3 (a connection: leg 1) -> 0.4 (a warp: leg 2); each leg's last walk carries its grass note."""
    sim = Sim()

    def on_walk(sim, x, y):
        if risk_on and (x, y) == risk_on:
            return {"status": "interrupted", "reason": "encounter_at_risk", "steps": 0, "hint": "no balls",
                    "grass": {"avoided": False, "needed": True, "note": "at risk"}}
        if (x, y) == (8, 2):
            r, note = warp_to(sim, "0.3", (0, 0)), note1
        elif (x, y) == (1, 1):
            r, note = warp_to(sim, "0.4", (1, 1)), note2
        else:
            return None
        return {**r, "grass": {"avoided": False, "needed": True, "note": note}} if note else r
    sim.on_walk = on_walk
    return sim


def test_every_legs_unused_area_note_is_kept_and_names_its_leg():
    r = _two_leg_sim("Route 101's encounter is still unused", "Route 102's encounter is still unused").travel_to([0, 4])
    assert r["status"] == "done" and len(r["legs"]) == 2
    assert r["grass"]["note"] == ("leg 1: Route 101's encounter is still unused; "
                                  "leg 2: Route 102's encounter is still unused")


def test_the_same_area_note_twice_is_not_repeated():
    from pipeline.exec.travel import _leg_note
    g = {"avoided": True, "needed_legs": []}
    for _ in range(2):           # one leg reporting its note again (an edge that walks twice) adds nothing
        _leg_note(g, 1, {"grass": {"note": "Route 101 is unused"}})
    assert g["note"] == "leg 1: Route 101 is unused"
    _leg_note(g, 2, {"grass": {"note": "Route 101 is unused"}})        # another leg is another line
    assert g["note"] == "leg 1: Route 101 is unused; leg 2: Route 101 is unused"
    _leg_note(g, 3, {})
    assert g["note"].count("leg") == 2


def test_an_empty_hint_is_filled_with_the_note_and_an_own_hint_is_kept():
    r = _two_leg_sim("Route 101 is unused", "Route 102 is unused").travel_to([0, 4], avoid_grass=False)
    assert r["hint"] == r["grass"]["note"] == "leg 1: Route 101 is unused; leg 2: Route 102 is unused"
    r = _two_leg_sim(None, None).travel_to([0, 4])
    assert "hint" not in r and "note" not in r["grass"]
    sim = _two_leg_sim("Route 101 is unused", None)       # a result with its own hint keeps it
    inner = sim.on_walk
    sim.on_walk = lambda s, x, y: ({**inner(s, x, y), "grass": {"avoided": False, "needed": True,
                                    "note": "Route 101 is unused"}} if (x, y) == (8, 2) else inner(s, x, y))
    r = sim.travel_to([0, 4], avoid_grass=True)
    assert r["hint"].startswith("no way around the tall grass on leg 1") and "Route 101" not in r["hint"]
    assert r["grass"]["note"] == "leg 1: Route 101 is unused"


def test_an_at_risk_party_stops_before_the_unused_tiles_with_encounter_at_risk():
    sim = _two_leg_sim("Route 101 is unused", "Route 102 is unused", risk_on=(1, 1))
    r = sim.travel_to([0, 4], confirm=False)
    assert r["status"] == "interrupted" and r["reason"] == "encounter_at_risk" and "no balls" in r["hint"]
    assert "confirm=True" in r["resume"] and sim.confirms == [False, False, False]
    assert (1, 1, False) == sim.walks[-1] and not sim.s.map_num == 4      # leg 2 never crossed


def test_plan_crosses_a_connection_then_a_warp():
    sim = Sim()
    p = sim._nav().plan(sim._locate(sim.s, sim.world), {"0.4:0"}, sim._gate_view(sim.s))
    assert [e["kind"] for e in p["edges"]] == ["connection", "warp"]


def test_not_in_overworld_refuses():
    sim = Sim()
    sim.s.mode, sim.s.text = "dialogue", "Hi!"
    r = sim.travel_to([0, 1])
    assert r["reason"] == "not_in_overworld" and "Hi!" in r["hint"] and sim.walks == []


def test_called_in_a_battle_is_interrupted_battle():
    sim = Sim()
    sim.s.mode = "battle"
    r = sim.travel_to([0, 1])
    assert r["status"] == "interrupted" and r["reason"] == "battle" and sim.walks == []


def test_already_there():
    r = Sim(pos=(1, 1), key="0.1").travel_to([0, 1])
    assert r["status"] == "done" and r["legs"] == []


def test_town_name_from_a_house_in_it_walks_outside():
    sim = Sim(pos=(1, 1), key="0.1")              # a building of Oldale Town
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.0", (3, 3)) if (x, y) == (1, 1) else None
    r = sim.travel_to("Oldale Town")
    assert r["status"] == "done" and r["state_summary"]["map"] == [0, 0]
    assert [l["kind"] for l in r["legs"]] == ["warp"] and r["map_name"] == "Oldale Town"


def test_swim_walks_on_water_only_when_swimming():
    from pipeline.exec.navigator import plan_path
    from pipeline.world import behaviors as B
    from tests.test_executor import make_world

    water = next(v for v in range(256) if B.is_water(v))
    w = make_world({(x, 0): water for x in range(1, 4)})
    assert plan_path(w, (0, 0), 0, (4, 0), [], avoid_grass=False) is not None  # around via row 1
    cells = {(x, 1): (1, 0) for x in range(0, 8)}
    w = make_world({(x, 0): water for x in range(1, 4)}, cells=cells)
    assert plan_path(w, (1, 0), 0, (3, 0), []) is None
    assert plan_path(w, (1, 0), 0, (3, 0), [], swim=True) == ["right", "right"]


def test_script_warp_edge_is_planned_around_not_crashed():
    g = Graph(nodes=[node("0.0", 0), node("0.5", 0), node("0.6", 0)],
              edges=[edge("0.0:0", "0.5:0", "script_warp", "story"), edge("0.0:0", "0.6:0", "warp")])
    n = Nav(g)
    assert n.plan("0.0:0", {"0.6:0"}, GateView())["edges"][0]["kind"] == "warp"
    r = n.plan("0.0:0", {"0.5:0"}, GateView())
    assert r["no_path"] and r["closed"][0]["gate"] == "story"


def test_locate_uses_the_rom_grid_like_the_graph(monkeypatch):
    """The live grid (a script opened the wall) would merge the two regions and renumber them; the graph's node ids
    come from the ROM grid, so travel locates the player on the ROM grid."""
    import pipeline.rom.extract.maps as maps_mod
    import pipeline.world.graph as graph_mod
    from tests.test_world_graph import make_map

    rom_map = make_map("0.0", ["..#.."])
    monkeypatch.setattr(maps_mod, "list_maps", lambda rom, profile: [NS(group=0, num=0, header_addr=0, mapsec_name="")])
    monkeypatch.setattr(graph_mod, "decode_map_header", lambda rom, raw, remap=None: rom_map.md)
    monkeypatch.setattr(graph_mod, "read_grid", lambda rom, md: rom_map.grid)

    class T(TravelMixin):
        rom = NS(bytes_at=lambda a, n: b"")
        profile = None

    t = T()
    t._travel_nav = Nav(Graph(nodes=[node("0.0", 0), node("0.0", 1)], edges=[]))
    live = NS(map=rom_map.md, grid=[0] * (14 * 20), grid_width=20)     # wall gone: one region live
    s = GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=4, y=0)
    assert t._locate(s, live) == "0.0:1"


def test_getting_ashore_walks_as_a_surfer():
    """The water -> land leg starts on the water: walk_to must plan it surfing, or the land is never entered."""
    sim = Sim(pos=(2, 1))
    r = sim.travel_to([0, 0, 0, 0])
    assert r["status"] == "done"
    assert sim.walks[0] == (2, 0, True) and sim.walks[-1] == (0, 0, False)


def test_a_run_of_current_edges_is_ridden_in_one_walk():
    """Every current tile is its own graph node: the run of `current` edges is one walk_to (swimming) to the calm
    water at its end, which walk_to's planner reaches by riding the current."""
    row = {(x, 0): i for i, x in enumerate((6, 5, 4, 3))} | {(7, 0): 0, (2, 0): 3, (1, 0): 3}
    g = Graph(nodes=[node("0.0", i, "water") for i in range(4)],
              edges=[edge("0.0:0", "0.0:1", "gate", "current", at=(6, 0)),
                     edge("0.0:1", "0.0:2", "gate", "current", at=(5, 0)),
                     edge("0.0:2", "0.0:3", "gate", "current", at=(4, 0))])
    sim = Sim(pos=(7, 0))
    sim._travel_nav = Nav(g)
    sim._regions = lambda key: (row, lambda i: f"{key}:{i}")
    r = sim.travel_to([0, 0, 1, 0])
    assert r["status"] == "done"
    assert sim.walks == [(3, 0, True), (1, 0, True)] and len(r["legs"]) == 2
    assert Nav(g).plan("0.0:0", {"0.0:3"}, GateView())["cost"] == 0


def test_gate_from_land_onto_water_is_not_walked_without_surf():
    """A cleared NPC (or a cut tree) between a dock and the sea leads onto water: walking there needs Surf too."""
    g = Graph(nodes=[node("0.0", 0), node("0.0", 1, "water")],
              edges=[edge("0.0:0", "0.0:1", "gate", "flag_clear:743"), edge("0.0:0", "0.0:1", "gate", "cut")])
    r = Nav(g).plan("0.0:0", {"0.0:1"}, GateView(badges={1}, hm={"Cut": True}, flag=lambda n: True))
    assert r["no_path"] and "Surf" in r["reason"]


def test_no_path_from_a_map_with_no_graph_exit_says_so():
    # the moving truck (25.40): its exits are warps to MAP_DYNAMIC that a coord script sets, so no graph edge
    sim = Sim(pos=(0, 0), key="0.5")
    sim._travel_nav = Nav(Graph(nodes=GRAPH.nodes + [node("0.5", 0)], edges=GRAPH.edges), map_names=NAMES, areas=AREAS)
    sim._regions = lambda key: ({(0, 0): 0, (4, 2): 0} if key == "0.5" else LABELS[key], lambda i: f"{key}:{i}")
    sim.world.map.warps = [NS(x=4, y=1), NS(x=4, y=2)]
    r = sim.travel_to([0, 0])
    assert r["status"] == "failed" and r["reason"] == "no_path" and sim.walks == []
    assert "no exit in the world graph" in r["hint"] and "get_state(detail=True)" in r["hint"]
    assert "(4, 1)" in r["hint"]


def flat_world(w, h, warps=(), connections=()):
    from pipeline.world.mapdata import MapData, Warp
    from pipeline.world.world import World
    md = MapData(0, w, h, bytes(1024), bytes(1024), warps=[Warp(x, y, 0, i, g, n) for x, y, i, g, n in warps],
                 connections=[NS(direction=d, offset=0, group=g, num=n) for d, g, n in connections])
    return World(0, 0, w, h, [0] * ((w + 15) * (h + 14)), md, {d for d, _, _ in connections})


def test_routes_count_steps_and_the_trainers_whose_sight_each_way_crosses():
    """tides-03: on Route 102 near Oldale the graph called Petalburg's Center (west, past the trainers) as near as
    Oldale's; in steps the east one is nearer, so the choice needs real steps and the sight lines on each way."""
    route = flat_world(10, 5, connections=[("west", 1, 1), ("east", 1, 2)])
    worlds = {"1.1": flat_world(5, 5, warps=[(2, 2, 0, 1, 3)]), "1.2": flat_world(5, 5, warps=[(2, 2, 0, 1, 4)]),
              "1.3": flat_world(3, 3, warps=[(1, 2, 0, 1, 1)]), "1.4": flat_world(3, 3, warps=[(1, 2, 0, 1, 2)])}
    g = Graph(nodes=[node(k, 0) for k in ("1.0", "1.1", "1.2", "1.3", "1.4")],
              edges=[edge("1.0:0", "1.1:0", "connection", at=(0, 2)), edge("1.0:0", "1.2:0", "connection", at=(9, 2)),
                     edge("1.1:0", "1.3:0", "warp", at=(2, 2)), edge("1.2:0", "1.4:0", "warp", at=(2, 2))])
    sim = Sim(pos=(7, 2), key="1.0")
    sim._travel_nav = Nav(g)
    sim.world = route
    sim._regions = lambda key: ({(7, 2): 0}, lambda i: f"{key}:{i}")
    sim._map_world = lambda key: worlds[key]
    rick = {"trainer": "Bug Catcher Rick", "at": [8, 0], "team": ["Wurmple Lv4"]}
    sights = {id(route): [{"tiles": {(8, y) for y in range(5)}, **rick}]}
    sim._watchers = lambda s, w, objects=None: sights.get(id(w), [])
    r = {x["map"]: x for x in sim._routes(["1.3", "1.4"], sim.s)}
    assert r["1.4"]["steps"] == 2 + 1 + 2 and r["1.4"]["trainers_on_path"] == [{**rick, "map": "1.0"}]
    assert r["1.3"]["steps"] == 7 + 1 + 2 and r["1.3"]["trainers_on_path"] == []
    # a trainer on a map ahead (from the ROM templates, no live objects) counts too
    sights[id(worlds["1.1"])] = [{"tiles": {(3, y) for y in range(5)}, "trainer": "Youngster Calvin", "at": [3, 0]}]
    r = {x["map"]: x for x in sim._routes(["1.3", "1.4"], sim.s)}
    assert [t["trainer"] for t in r["1.3"]["trainers_on_path"]] == ["Youngster Calvin"]
    assert r["1.3"]["trainers_on_path"][0]["map"] == "1.1"
    assert "two_trainers" not in r["1.3"] and "two_trainers" not in r["1.4"]
    # a doubleBattle trainer is no wall (D-156); a tile two trainers see at once marks the way (heal ranks it last)
    sights[id(route)] = [{"tiles": {(8, y) for y in range(5)}, **rick, "double": True}]
    assert "two_trainers" not in {x["map"]: x for x in sim._routes(["1.4"], sim.s)}["1.4"]
    sights[id(route)].append({"tiles": {(8, y) for y in range(5)}, "trainer": "Lass Tiana", "at": [8, 4]})
    assert {x["map"]: x for x in sim._routes(["1.4"], sim.s)}["1.4"]["two_trainers"] is True


def test_a_repeated_scripted_stop_has_no_resume():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "dialogue", "steps": 1, "repeated_stop": True,
                                     "hint": 'on screen: "Wait!"; twice in a row'}
    r = sim.travel_to([0, 1])
    assert r["reason"] == "dialogue" and r["repeated_stop"] and "resume" not in r and '"Wait!"' in r["hint"]


def _ahead_sim():
    """Route 1.0 (player at (7, 2)) west to 1.1, whose warp at (2, 2) leads into 1.3; arrival on 1.1 is (4, 2)."""
    worlds = {"1.1": flat_world(5, 5, warps=[(2, 2, 0, 1, 3)]), "1.3": flat_world(3, 3, warps=[(1, 2, 0, 1, 1)])}
    g = Graph(nodes=[node(k, 0) for k in ("1.0", "1.1", "1.3")],
              edges=[edge("1.0:0", "1.1:0", "connection", at=(0, 2)), edge("1.1:0", "1.3:0", "warp", at=(2, 2))])
    sim = Sim(pos=(7, 2), key="1.0")
    sim._travel_nav = Nav(g)
    sim.world = flat_world(10, 5, connections=[("west", 1, 1)])
    sim._regions = lambda key: ({(7, 2): 0}, lambda i: f"{key}:{i}")
    sim._map_world = lambda key: worlds[key]
    return sim, worlds


def npc(x, y, flag=0, **kw):
    from pipeline.world.mapdata import ObjectEvent
    return ObjectEvent(local_id=1, graphics_id=5, x=x, y=y, elevation=0, script=0, flag_id=flag, **kw)


def test_routes_on_a_map_ahead_go_around_an_npc_template_and_not_a_hidden_one():
    """Item 74: maps ahead were planned with no objects, so a route ran through an NPC's (or a trainer's) tile."""
    sim, worlds = _ahead_sim()
    sim._watchers = lambda s, w, objects=None: []
    assert sim._routes(["1.3"], sim.s)[0]["steps"] == 7 + 1 + 2
    worlds["1.1"].map.objects = [npc(3, 2)]                     # on the straight line (4, 2) -> (2, 2)
    assert sim._routes(["1.3"], sim.s)[0]["steps"] == 7 + 1 + 4
    worlds["1.1"].map.objects = [npc(3, 2, flag=0x20)]          # its hide flag is set: not there
    sim.s.flags = bytes(4) + b"\x01"
    assert sim._routes(["1.3"], sim.s)[0]["steps"] == 7 + 1 + 2


def test_routes_on_the_current_map_use_live_objects_not_templates():
    sim, _ = _ahead_sim()
    sim._watchers = lambda s, w, objects=None: []
    sim.world.map.objects = [npc(6, 2)]                         # a template on the path, not there live
    assert sim._routes(["1.3"], sim.s)[0]["steps"] == 7 + 1 + 2
    sim.s.objects = [Obj(1, 5, 2, 0, 5, False)]                 # a live NPC on the path: walk around it
    assert sim._routes(["1.3"], sim.s)[0]["steps"] == 7 + 2 + 1 + 2


def test_a_trainer_in_a_one_tile_corridor_on_a_map_ahead_is_not_a_free_route():
    """The only way runs through a wandering trainer's tile: its sight (all four ways) covers the corridor, so it is
    counted on the path. (A trainer that never moves, a FACE_* type, is a wall there instead: navigator.STILL_TYPES.)"""
    from pipeline.state.reader import MAP_OFFSET
    sim, worlds = _ahead_sim()
    sim._watchers = lambda s, w, objects=None: Executor._watchers(sim, s, w, objects)
    sim._battle_triggers = lambda s, w: []
    sim._trainer_id = lambda script: None
    sim._trainer_info = lambda tid: {"trainer": "Youngster Calvin"}
    w = worlds["1.1"]
    for gx in range(w.grid_width):                              # walls on rows 1 and 3: row 2 is a corridor
        for y in (1, 3):
            w.grid[(y + MAP_OFFSET) * w.grid_width + gx] = 1 << 10
    w.map.objects = [npc(3, 2, movement_type=2, trainer_type=1, trainer_range=3)]     # MOVEMENT_TYPE_WANDER_AROUND
    r = sim._routes(["1.3"], sim.s)
    assert [t["trainer"] for t in r[0]["trainers_on_path"]] == ["Youngster Calvin"]


def test_nudge_never_steps_onto_the_other_tile_of_a_two_wide_door():
    from pipeline.world.mapdata import MapData, Warp
    from pipeline.world.world import World
    w, h, gw = 8, 6, 23
    grid = [0] * (gw * (h + 14))
    for x, y in ((3, 2), (3, 4), (2, 3)):
        grid[(y + 7) * gw + x + 7] = 1 << 10
    for x in (3, 4):
        grid[(3 + 7) * gw + x + 7] = 1                         # metatile 1: a door (the table below)
    table = bytearray(1024)
    table[2] = 0x60                                            # MB_NON_ANIMATED_DOOR
    world = World(0, 0, w, h, grid, MapData(0, w, h, bytes(table), bytes(1024),
                                            warps=[Warp(3, 3, 0, 0, 1, 1), Warp(4, 3, 0, 1, 1, 1)]), set())
    walks = []
    fake = NS(walk_to=lambda x, y, **kw: walks.append((x, y)) or {"status": "done", "steps": 1})
    s = GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=3, y=3, objects=[])
    r = TravelMixin._nudge_warp(fake, {"at": [3, 3]}, s, world, "0.0", 0)
    assert r["reason"] == "warp_did_not_fire" and walks == []


def test_detour_limit_reaches_each_leg_and_the_detours_add_up():
    sim = Sim()
    seen = []

    def walk(x, y, *, avoid_grass=True, max_steps=200, swim=False, fight_trainers=False, confirm=True, detour_limit=1.5):
        seen.append(detour_limit)
        r = warp_to(sim, "0.1", (1, 1)) if (x, y) == (3, 3) else {"status": "done", "reason": "reached", "steps": 3}
        if (x, y) == (2, 2):
            sim.s.x, sim.s.y = x, y
        return {**r, "trainers": {"avoided": True, "on_path": [], "detour_steps": 4, "short_way": ["Youngster A"]}}
    sim.walk_to = walk
    r = sim.travel_to([0, 1, 2, 2], detour_limit=None)
    assert r["status"] == "done" and seen == [None, None]
    assert r["trainers"]["detour_steps"] == 8 and r["trainers"]["short_way"] == ["Youngster A"] * 2


def test_a_detour_stop_resumes_with_either_choice():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "trainer_ahead", "steps": 0, "hint": "around",
                                     "detour": True}
    r = sim.travel_to([0, 1])
    assert r["detour"] is True and "fight_trainers=True" in r["resume"] and "detour_limit=None" in r["resume"]


def test_the_final_tile_walk_passes_on_a_detour_stop():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "trainer_ahead", "steps": 0, "detour": True}
    r = sim.travel_to([0, 0, 2, 2])
    assert r["reason"] == "trainer_ahead" and r["detour"] is True


def test_a_leg_moved_by_a_step_trigger_has_no_resume_and_names_it():
    t = {"at": [3, 0], "kind": "push_back", "what": "a step trigger at (3,0) pushes you back"}
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "step_trigger", "steps": 1, "trigger": t,
                                     "hint": "the press right from (2, 0) left you at (1, 0)"}
    r = sim.travel_to([0, 1])
    assert r["reason"] == "step_trigger" and "resume" not in r and r["trigger"] == t


def test_a_dialogue_stop_on_a_trigger_keeps_its_trigger_and_a_leg_names_its_crossings():
    t = {"at": [3, 0], "kind": "scene", "what": "a step trigger at (3,0) starts a scene"}
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "dialogue", "steps": 1, "trigger": t,
                                     "triggers_on_path": [t], "hint": 'on screen: "Hey!"'}
    r = sim.travel_to([0, 1])
    assert r["reason"] == "dialogue" and r["trigger"] == t and r["legs"][-1]["triggers_on_path"] == [t]


# -- prompt doors and the obstacle's own cell ---------------------------------------------------

def test_a_prompt_door_is_open_by_the_checks_it_can_read_and_tried_on_a_variable():
    door = {**edge("8.1:0", "8.1:1", "script_warp", "prompt_door", at=(1, 0))}
    assert GateView().check(door) == (True, None)
    beaten = {**door, "needs": [{"trainer": 0x47, "beaten": True}]}
    ok, why = GateView(trainer_beaten=lambda t: False).check(beaten)
    assert not ok and why == "the door at (1, 0) of map 8.1 opens only once trainer 71 is beaten"
    assert GateView(trainer_beaten=lambda t: t == 0x47).check(beaten) == (True, None)
    assert GateView(flag=lambda n: n == 0x500 + 0x47).check(beaten) == (True, None)   # unknown base: tried at the door
    assert GateView().unknown_doors([beaten]) == [{"map": "8.1", "at": [1, 0], "needs": [
        "once trainer 71 is beaten"]}]
    assert GateView().check({**door, "needs": [{"var": 0x4085, "op": ">=", "value": 6}]}) == (True, None)
    ok, why = GateView().check({**door, "needs": [{"item": 734, "held": True}]})
    assert not ok and why.endswith("the bag is unread")
    assert not GateView().check(edge("8.1:0", "8.1:1", "script_warp", "story"))[0]


def _door_sim(text, prompt, to="8.1", needs=({"var": 0x4085, "op": ">=", "value": 6},)):
    g = Graph(nodes=[node("8.1", 0), node(to, 1)],
              edges=[{**edge("8.1:0", f"{to}:1", "script_warp", "prompt_door", at=(1, 0)), "needs": list(needs)}])
    sim = Sim(pos=(3, 3), key="8.1")
    sim._travel_nav = Nav(g)
    labels = {(1, 1): 0, (1, 2): 0, (3, 3): 0, (5, 5): 1}
    sim._regions = lambda key: (labels, lambda i: f"{key}:{i}")
    sim.world = flat_world(8, 8)
    sim.dialog = (text, prompt)
    return sim


def test_travel_walks_up_to_a_prompt_door_facing_it_and_stops_at_its_question():
    sim = _door_sim("SPEED ROOM, the sign says. Do you want to go through?", True)
    r = sim.travel_to([8, 1, 5, 5], try_doors=True)
    assert sim.walks == [(1, 2, False), (1, 1, False)] and sim.interacts == ["up"] and sim.chooses == []
    assert (r["status"], r["reason"], r["door"]) == ("interrupted", "prompt_door", {"at": [1, 0], "map": "8.1",
                                                                                     "face": "up"})
    assert "choose(0) (YES)" in r["resume"] and "go through?" in r["hint"]
    assert r["legs"][0]["gate"] == "prompt_door" and "game variable 0x4085 >= 6" in r["legs"][0]["needs"][0]


def test_a_prompt_door_that_says_it_is_locked_fails_and_names_what_opens_it():
    sim = _door_sim("This door appears to be locked right now.", False)
    r = sim.travel_to([8, 1, 5, 5], try_doors=True)
    assert (r["status"], r["reason"]) == ("failed", "door_locked") and "resume" not in r
    assert "locked right now" in r["hint"] and "0x4085 >= 6" in r["hint"]


@pytest.mark.parametrize("to", ["8.2", "8.1"])     # another map; a sign that sends you back into the same one
def test_a_prompt_doors_stop_quotes_the_question_and_names_where_its_warp_leads(to):
    r = _door_sim("Go back to the entrance?", True, to=to).travel_to([int(v) for v in to.split(".")] + [5, 5],
                                                                    try_doors=True)
    assert r["reason"] == "prompt_door", r
    assert "'Go back to the entrance?'" in r["hint"] and f"warp leading to map {to}:" in r["hint"]
    assert "choose(0) (YES) to go there" in r["hint"] and "call travel_to again with the same target" in r["hint"]
    assert r["resume"] == "choose(0) (YES), then call travel_to again with the same target and try_doors=True"


def test_a_field_move_faces_the_obstacles_own_cell_named_by_the_graph():
    sim = Sim(pos=(5, 5), objects=[Obj(5, 5, 6, 3, 0, False)])
    e = {**edge("0.0:0", "0.0:2", "gate", "cut", at=(5, 5)), "obstacle": [5, 6]}
    assert sim._obstacle_dir(nav(), e, sim._state(), sim.world, (5, 5)) == "down"
    sim.s.objects = []
    assert sim._obstacle_dir(nav(), e, sim._state(), sim.world, (5, 5)) == "present-gone"
    assert sim._obstacle_dir(nav(), {**e, "obstacle": [7, 7]}, sim._state(), sim.world, (5, 5)) is None


def _rec(kind, moves=False):
    return {"at": [3, 0], "elevation": 0, "var": 0x4003, "value": 0, "script": "0x08000001", "kind": kind, "item": None,
            "kinds": [kind], "branches": [{"when": [], "classes": [kind], "moves_player": moves}]}


def test_every_record_on_a_trigger_tile_is_named_and_only_costed_ones_are_listed():
    sim = Sim()
    recs = {(3, 0): [_rec("scene"), _rec("push_back", moves=True), _rec("ambient"), _rec("map_change")]}
    t = sim._trigger_on(recs, [(3, 0)], 3, moving=True)
    assert t["kind"] == "push_back" and t["what"].count("; also a step trigger at (3,0)") == 3
    assert sim._trigger_on(recs, [(3, 0)], 3)["kind"] == "push_back"           # a costed kind before the scene
    assert [v["kind"] for v in sim._triggers_crossed(recs, [(3, 0, 3)])] == ["push_back", "map_change"]


def test_the_bag_is_read_by_each_items_own_pocket_and_an_unread_pocket_is_not_held(monkeypatch):
    import pipeline.state.bag as bag

    sim = Sim()
    sim._item_table = lambda: {734: {"id": 734, "name": "Go-Goggles", "pocket": "Items"},
                               5: {"id": 5, "name": "Pass", "pocket": "Key Items"}}
    monkeypatch.setattr(bag, "read_bag", lambda c, p, i: {"Items": [{"id": 734}], "Key Items": "not_discovered"})
    monkeypatch.setattr(bag, "pocket_flags", lambda p: {})
    g = TravelMixin._gate_view(sim, sim._state())
    assert (g.holds(734), g.holds(5)) == (True, None)
    gate = edge("0.0:0", "0.0:1", "gate", "item:5", at=(2, 3))
    assert not g.check(gate)[0] and "the bag is unread" in g.check(gate)[1]


# -- a room a script changed: the trip starts from the live grid (Task 20)
GYM = Graph(nodes=GRAPH.nodes + [node("0.6", 0), node("0.6", 1)],
            edges=GRAPH.edges + [edge("0.6:1", "0.0:0", "warp", at=(2, 4))])


def _gym_sim(pos, rom_labels, walls=()):
    """Gym 0.6 (5x5, exit warp (2,4) to the town): the ROM grid's regions are `rom_labels`; the live grid is open
    except `walls` (a barrier a script opened is open here, still a wall in the ROM layout)."""
    from pipeline.state.reader import MAP_OFFSET

    sim = Sim(pos=pos, key="0.6")
    sim._travel_nav = Nav(GYM, map_names=NAMES, areas=AREAS)
    sim._regions = lambda key: (rom_labels if key == "0.6" else LABELS[key], lambda i: f"{key}:{i}")
    sim.world = flat_world(5, 5, warps=[(2, 4, 0, 0, 0)])
    for x, y in walls:
        sim.world.grid[(y + MAP_OFFSET) * sim.world.grid_width + x + MAP_OFFSET] = 1 << 10
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.0", (3, 3)) if (sim.s.map_num, x, y) == (6, 2, 4) else None
    return sim


# ROM layout: a barrier on row 2 cuts the player's region (0.6:0) off from the exit's (0.6:1)
SPLIT = {(x, y): 0 for x in range(5) for y in (0, 1)} | {(x, y): 1 for x in range(5) for y in (3, 4)}


def test_a_room_a_script_opened_is_left_by_the_live_grid_before_the_graph_takes_over():
    sim = _gym_sim((2, 0), SPLIT)
    r = sim.travel_to([0, 0])
    assert (r["status"], r["reason"]) == ("done", "reached")
    assert sim.walks == [(2, 4, False)]
    assert r["legs"][0]["kind"] == "live_grid" and r["legs"][0]["at"] == [2, 4]


def test_no_warp_reachable_on_the_live_grid_is_no_path_naming_the_warps_tried_and_the_live_region():
    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5)])
    r = sim.travel_to([0, 0])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == []
    assert r["tried_warps"] == [[2, 4]] and r["live_nodes"] == ["0.6:0"]
    assert "live grid" in r["hint"]


def test_a_tile_the_rom_walls_off_is_located_by_the_live_region_when_it_matches_one_node():
    rom = {(0, 0): 0, (1, 0): 0}           # the player's (4,2) is a wall in the ROM layout, 3 tiles from region 0
    sim = _gym_sim((4, 2), rom, walls=[(x, 2) for x in range(4)] + [(3, 3), (3, 4)])
    sim._travel_nav = Nav(Graph(nodes=GYM.nodes, edges=GYM.edges + [edge("0.6:0", "0.0:0", "warp", at=(0, 0))]),
                          map_names=NAMES, areas=AREAS)
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.0", (3, 3)) if (sim.s.map_num, x, y) == (6, 0, 0) else None
    r = sim.travel_to([0, 0])
    assert (r["status"], r["reason"]) == ("done", "reached") and r["legs"][0]["kind"] == "warp"
    assert sim.walks == [(0, 0, False)]


def test_a_tile_on_no_region_with_a_live_region_matching_two_nodes_says_so_and_picks_neither():
    rom = {(0, 0): 0, (4, 0): 1}
    sim = _gym_sim((1, 4), rom)
    sim._travel_nav = Nav(Graph(nodes=GYM.nodes, edges=GRAPH.edges), map_names=NAMES, areas=AREAS)
    r = sim.travel_to([0, 0])
    assert (r["status"], r["reason"]) == ("failed", "not_on_graph") and sim.walks == []
    assert r["live_nodes"] == ["0.6:0", "0.6:1"] and r["tried_warps"] == []
    assert "2 regions" in r["hint"]


def test_a_prompt_door_front_the_live_grid_walls_off_is_not_walked_to():
    from pipeline.state.reader import MAP_OFFSET

    sim = _door_sim("SPEED ROOM. Go through?", True)
    for x, y in ((1, 0), (0, 1), (2, 1), (1, 2)):   # the door, and a script walled its only front tile in
        sim.world.grid[(y + MAP_OFFSET) * sim.world.grid_width + x + MAP_OFFSET] = 1 << 10
    r = sim.travel_to([8, 1, 5, 5], try_doors=True)
    assert (r["status"], r["reason"]) == ("failed", "no_door_front") and sim.walks == [] and sim.interacts == []
    assert "live grid" in r["hint"]


def test_a_leg_stopped_by_a_next_map_trainer_carries_the_arrival_and_resumes_with_fight_trainers():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "trainer_ahead", "steps": 2, "hint": "x",
                                     "arrival": {"map": "0.1", "at": [1, 1]}}
    r = sim.travel_to([0, 1])
    assert r["arrival"] == {"map": "0.1", "at": [1, 1]} and "fight_trainers=True" in r["resume"]


def test_a_live_grid_failure_names_the_gate_that_closes_the_way_past_the_exit():
    """Review of 161e8ff: the exit the live grid reaches leads on, but past it a Cut tree the player can't cut."""
    sim = _gym_sim((2, 0), SPLIT)
    sim.hm, sim.s.badges = {"Cut": False}, []
    r = sim.travel_to([0, 0, 6, 5])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == []
    assert r["closed"][0]["gate"] == "cut" and "cut at 0.0" in r["hint"] and "every gate open" not in r["hint"]


def test_routes_from_a_tile_off_the_rom_regions_start_from_the_live_region():
    sim = _gym_sim((2, 0), {(0, 4): 1, (4, 4): 1})      # (2, 0) is 4 tiles from any ROM region
    sim._watchers = lambda s, w, objects=None: []
    assert [r["map"] for r in sim._routes(["0.0"], sim.s)] == ["0.0"]
    walled = _gym_sim((2, 0), {(0, 4): 1, (4, 4): 1}, walls=[(1, 4), (3, 4), (2, 3)])    # the exit warp walled off
    walled._watchers = lambda s, w, objects=None: []
    assert walled._routes(["0.0"], walled.s) == []


def test_the_nearest_region_fallback_needs_the_live_grid_to_join_the_player_to_it_alone():
    sim = _gym_sim((1, 1), {(0, 0): 0, (4, 4): 1})      # (0, 0) is next to the player; the open room joins both
    assert sim._locate(sim.s, sim.world) is None
    sealed = _gym_sim((1, 1), {(0, 0): 0}, walls=[(1, 0), (0, 1), (2, 1), (1, 2)])
    assert sealed._locate(sealed.s, sealed.world) is None
    alone = _gym_sim((1, 1), {(0, 0): 0}, walls=[(2, 0), (2, 1), (0, 2), (1, 2), (2, 2)])
    assert alone._locate(alone.s, alone.world) == "0.6:0"
    alone._live_nodes = lambda s, w: None              # the room in memory can not be read: no start, said so
    assert alone._locate(alone.s, alone.world) is None
    r = alone.travel_to([0, 0])
    assert r["status"] == "failed" and r.get("live_unread") is True and "could not be read" in r["hint"]


def test_the_live_grid_escape_takes_the_shortest_walk_not_the_nearest_warp_in_a_line():
    sim = _gym_sim((0, 0), {(0, 0): 0, (0, 1): 0, (4, 4): 1}, walls=[(1, y) for y in range(4)])
    sim._travel_nav = Nav(Graph(nodes=GYM.nodes, edges=GRAPH.edges + [edge("0.6:1", "0.0:0", "warp", at=(2, 0)),
                                                                      edge("0.6:1", "0.0:0", "warp", at=(0, 4))]),
                          map_names=NAMES, areas=AREAS)
    sim.world.map.warps = sim.world.map.warps[:0]
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.0", (3, 3)) if sim.s.map_num == 6 else None
    r = sim.travel_to([0, 0])
    assert r["status"] == "done" and sim.walks == [(0, 4, False)]


def test_a_room_in_memory_that_cannot_be_read_says_so():
    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5)])
    sim._live_nodes = lambda s, w: None
    r = sim.travel_to([0, 0])
    assert r["reason"] == "no_path" and r["live_unread"] is True and "could not be read" in r["hint"]


def test_a_door_whose_lock_cannot_be_read_stops_the_trip_before_any_press_until_confirmed():
    """Review of 431d36a: the lock was named only at the door, after every earlier leg was walked."""
    sim = _door_sim("SPEED ROOM. Go through?", True)
    r = sim.travel_to([8, 1, 5, 5])
    assert (r["status"], r["reason"]) == ("interrupted", "door_condition_unknown") and sim.walks == []
    assert r["doors"] == [{"map": "8.1", "at": [1, 0], "needs": [GateView().need_text(
        {"var": 0x4085, "op": ">=", "value": 6})]}]
    assert "try_doors=True" in r["hint"] and "0x4085 >= 6" in r["hint"]


def test_the_door_and_the_encounter_each_keep_their_own_consent():
    """Review of 2f8247a: confirm=True answered the door stop and the encounter stop at once."""
    sim = _door_sim("SPEED ROOM. Go through?", True)
    r = sim.travel_to([8, 1, 5, 5], confirm=True)            # the encounter's consent does not open the door stop
    assert r["reason"] == "door_condition_unknown" and sim.walks == []
    sim = _door_sim("SPEED ROOM. Go through?", True)
    sim.travel_to([8, 1, 5, 5], try_doors=True)               # the door's consent does not waive the encounter stop
    assert sim.walks and not any(sim.confirms)


def test_a_door_whose_room_a_variable_picks_after_the_question_is_closed_for_planning():
    door = {**edge("8.1:0", "8.1:1", "script_warp", "prompt_door", at=(1, 0)),
            "needs": [{"var": 0x4085, "op": "==", "value": 3, "picks": True}]}
    ok, why = GateView().check(door)
    assert not ok and "which room the door at (1, 0) of map 8.1 leads to is picked by a game variable (not readable)" == why
    assert GateView().unknown_doors([door]) == []


def test_a_door_reached_from_the_side_that_interact_refuses_names_its_front_tile_and_no_resume():
    sim = _door_sim("SPEED ROOM. Go through?", True)
    sim.interact = lambda d=None: {"status": "failed", "reason": "door_ahead", "steps": 0, "hint": "door"}
    r = sim.travel_to([8, 1, 5, 5], try_doors=True)
    assert r["reason"] == "door_ahead" and "resume" not in r
    assert "(1, 1)" in r["hint"] and "walk_to(1, 0)" in r["hint"] and "Face up" not in r["hint"]   # 380: no unworkable hint


def test_a_walk_to_the_door_front_that_lands_elsewhere_presses_nothing_there():
    sim = _door_sim("SPEED ROOM. Go through?", True)
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.0", (3, 3)) if (x, y) == (1, 1) else None
    r = sim.travel_to([8, 1, 5, 5], try_doors=True)
    assert sim.interacts == [] and r["legs"][0]["result"] == "done/reached"


def test_the_unread_bag_refusal_names_the_item():
    e = {**edge("0.0:0", "0.0:2", "gate", "item:734", at=(5, 5))}
    ok, why = GateView(item_names={734: "Go-Goggles"}).check(e)
    assert not ok and "needs Go-Goggles: the bag is unread" in why


def test_a_bad_target_lists_the_towns_buildings():
    """Task 24: a wrong building name in a known town gets that town's named buildings, never a guess."""
    sim = Sim(pos=(1, 1), key="0.1")
    sim._travel_nav.map_names = {**sim._travel_nav.map_names, "0.1": "Oldale Town: Devon Corp."}
    sim._travel_nav.towns = {"0.0": "Oldale Town", "0.1": "Oldale Town", "0.3": "Route 9", "0.4": "Cave"}
    r = sim.travel_to("Oldale Bakery")
    assert (r["status"], r["reason"]) == ("failed", "bad_target") and sim.walks == []
    assert r["buildings"] == ["Oldale Town: Devon Corp."] and "`buildings`" in r["hint"]


def test_place_names_keep_the_gender_signs():
    from pipeline.exec.travel import _norm

    assert _norm("Nidoran♂ House") != _norm("Nidoran♀ House")


# -- rides (D-199): travel_to walks to a ride's start, stops and names it; it never rides
def _ride_sim(ride: dict, extra_edges=()):
    """Map 0.0 (land 0) with a ride at (4, 2) to the island 0.7, whose warp leads into the house 0.8."""
    g = Graph(nodes=[node("0.0", 0), node("0.7", 0), node("0.8", 0)],
              edges=[{**edge("0.0:0", "0.7:0", "script_warp", "story", at=(4, 2)), **ride},
                     edge("0.7:0", "0.8:0", "warp", at=(1, 1)), *extra_edges])
    labels = {"0.0": {(x, y): 0 for x in range(6) for y in range(4) if (x, y) != (4, 2)},
              "0.7": {(1, 1): 0, (2, 2): 0}, "0.8": {(0, 0): 0}}
    sim = Sim(pos=(0, 0))
    sim._travel_nav = Nav(g, map_names={"0.0": "Port", "0.7": "Isle", "0.8": "Isle"})
    sim._regions = lambda key: (labels[key], lambda i: f"{key}:{i}")
    return sim


def test_an_island_behind_a_ride_stops_at_the_ride_and_names_it():
    sim = _ride_sim({"hide_flag": 740, "checks": {"items": [], "flags": [149]}})
    r = sim.travel_to([0, 8])
    assert (r["status"], r["reason"]) == ("interrupted", "ride"), r
    assert sim.walks == [(4, 1, False)] and sim.interacts == [] and sim.chooses == []      # nothing pressed at the ride
    ride = r["ride"]
    assert ride["map"] == "0.0" and ride["at"] == [4, 2] and ride["to"] == "0.7" and ride["to_name"] == "Isle"
    assert ride["stand"] == [4, 1] and ride["face"] == "down"
    assert "story flag 740" in ride["condition"] and "may not be offered yet" in r["hint"]
    assert "interact" in r["hint"] and "choose (YES is 0)" in r["hint"] and "never rides" in r["hint"]
    again = sim.travel_to([0, 8])                                   # called again at the ride: the same stop, no walk
    assert again["reason"] == "ride" and len(sim.walks) == 1 and again["legs"] == []


def test_a_ride_with_an_unknown_condition_is_named_never_dropped_or_sure():
    r = _ride_sim({"var_gated": True}).travel_to([0, 7])
    assert r["reason"] == "ride" and "game variable" in r["ride"]["condition"]
    assert "this ride may not be offered yet" in r["hint"]
    sim = _ride_sim({"ride": True})
    sim.s.flags = bytes(200)                                        # an unconditioned ride: nothing in doubt
    r = sim.travel_to([0, 7])
    assert r["reason"] == "ride" and "condition" not in r["ride"] and "Note" not in r["hint"]
    sim = _ride_sim({"hide_flag": 740})
    sim.s.flags = bytes(200)                                        # its hide flag read clear: offered
    assert "condition" not in sim.travel_to([0, 7])["ride"]
    r = _ride_sim({"ride": True, "at": [0, 0]}).travel_to([0, 7])  # a map script's ride: no tile to walk to
    assert (r["status"], r["reason"]) == ("failed", "ride") and "map script" in r["hint"] and "stand" not in r["ride"]


def test_a_ride_stop_says_how_the_ride_goes_when_the_edge_does():
    sim = _ride_sim({"ride": True, "via": "cable car"})
    sim.s.flags = bytes(200)
    assert sim.travel_to([0, 7])["ride"]["via"] == "cable car"
    sim = _ride_sim({"ride": True})
    sim.s.flags = bytes(200)
    assert "via" not in sim.travel_to([0, 7])["ride"]


def test_a_normal_path_is_unchanged_and_a_doubtful_ride_is_not_preferred():
    sim = _ride_sim({"hide_flag": 740}, [edge("0.0:0", "0.7:0", "warp", at=(5, 3))])

    def on_walk(sim, x, y):
        if (x, y) == (5, 3):
            return warp_to(sim, "0.7", (1, 1))
    sim.on_walk = on_walk
    r = sim.travel_to([0, 7])
    assert (r["status"], r["reason"]) == ("done", "reached") and "ride" not in r and sim.walks == [(5, 3, False)]
    gates = GateView()
    nav_ = sim._nav()
    long_way = {"cost": 9.0, "edges": []}
    sure = _ride_sim({"ride": True})
    sure.s.flags = bytes(200)
    assert sure._ride_plan(sure._nav(), "0.0:0", {"0.7:0"}, gates, long_way, sure.s)["edges"][0]["gate"] == "story"
    assert sim._ride_plan(nav_, "0.0:0", {"0.7:0"}, gates, long_way, sim.s) is None   # in doubt: the walk wins


def test_the_door_consent_is_asked_after_a_live_grid_leg_before_any_press_at_the_door():
    """Final review (world 3): the consent was checked only while no leg had been walked."""
    g = Graph(nodes=[node("0.6", 0), node("0.6", 1), node("0.0", 0), node("0.0", 5)],
              edges=[edge("0.6:1", "0.0:0", "warp", at=(2, 4)),
                     {**edge("0.0:0", "0.0:5", "script_warp", "prompt_door", at=(1, 0)),
                      "needs": [{"var": 0x4085, "op": ">=", "value": 6}]}])
    sim = _gym_sim((2, 0), SPLIT)
    sim._travel_nav = Nav(g, map_names=NAMES, areas=AREAS)
    town = {(1, 1): 0, (3, 3): 0, (6, 6): 5}
    sim._regions = lambda key: (SPLIT if key == "0.6" else town, lambda i: f"{key}:{i}")
    sim.dialog = ("Go through?", True)
    r = sim.travel_to([0, 0, 6, 6])
    assert (r["status"], r["reason"]) == ("interrupted", "door_condition_unknown"), r
    assert sim.walks == [(2, 4, False)] and sim.interacts == [] and r["legs"][0]["kind"] == "live_grid"
    assert "nothing was pressed at a door" in r["hint"]
    sim = _gym_sim((2, 0), SPLIT)
    sim._travel_nav = Nav(g, map_names=NAMES, areas=AREAS)
    sim._regions = lambda key: (SPLIT if key == "0.6" else town, lambda i: f"{key}:{i}")
    sim.dialog = ("Go through?", True)
    r = sim.travel_to([0, 0, 6, 6], try_doors=True)                # with the consent the door is tried
    assert sim.interacts and r["reason"] == "prompt_door"


def test_a_rides_own_checked_flags_and_items_are_named_and_such_a_ride_loses_to_a_walk():
    """Final review (world 2): a ride whose script checks a story flag first was called surely offered."""
    from pipeline.exec.travel import ride_doubt

    flags = bytearray(200)
    flags[149 // 8] |= 1 << (149 % 8)
    s = NS(flags=bytes(flags), flag=lambda n: bool(flags[n // 8] >> (n % 8) & 1))
    e = {"kind": "script_warp", "gate": "story", "ride": True, "checks": {"flags": [149, 189], "items": [5]}}
    why = ride_doubt(e, s, GateView(key_items=set(), item_names={5: "Letter"}))
    assert "story flag 189 first" in why and "149" not in why and "Letter" in why
    assert ride_doubt({**e, "checks": {"flags": [149], "items": [5]}}, s, GateView(key_items={5})) is None
    assert "item 5" in ride_doubt({**e, "checks": {"items": [5]}}, s)          # the bag unread: not known held
    sim = _ride_sim({"ride": True, "checks": {"items": [], "flags": [189]}})
    sim.s.flags = bytes(200)
    r = sim.travel_to([0, 7])
    assert r["reason"] == "ride" and "story flag 189" in r["ride"]["condition"] and "189" in r["hint"]
    assert sim._ride_plan(sim._nav(), "0.0:0", {"0.7:0"}, GateView(), {"cost": 9.0, "edges": []}, sim.s) is None


def test_heal_at_center_behind_a_ride_stops_at_the_ride_and_a_second_call_neither_walks_nor_presses():
    """Final review (world 1, 4): heal_at_center turned travel's ride stop into "call again", which walked back to
    the same stop for ever, and dropped `ride`."""
    from pipeline.exec.field import FieldMixin

    class HealSim(Sim):
        heal_at_center = FieldMixin.heal_at_center

        def _heal_items_line(self, s):
            return None

    sim = _ride_sim({"ride": True})
    sim.__class__ = HealSim
    sim.s.flags = bytes(200)
    sim._travel_nav.places = [{"kind": "pokemon_center", "map": "0.8", "town": "Isle",
                               "object": {"x": 0, "y": 0, "local_id": 1}}]
    sim._watchers = lambda s, w, objects=None: []
    r = sim.heal_at_center()
    assert (r["status"], r["reason"]) == ("interrupted", "ride"), r
    assert "resume" not in r and r["ride"]["to"] == "0.7" and "call heal_at_center again" in r["hint"]
    assert "face down and interact" in r["hint"] and sim.walks == [(4, 1, False)] and sim.interacts == []
    again = sim.heal_at_center()
    assert again["reason"] == "ride" and "resume" not in again and again["ride"] == r["ride"]
    assert sim.walks == [(4, 1, False)] and sim.interacts == [] and sim.chooses == []


def test_the_walk_to_a_ride_stops_as_any_leg_and_resumes_keep_try_doors():
    t = {"at": [3, 0], "kind": "push_back", "what": "a step trigger pushes you back"}
    sim = _ride_sim({"ride": True})
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "step_trigger", "steps": 1, "trigger": t}
    r = sim.travel_to([0, 7])
    assert r["reason"] == "step_trigger" and "resume" not in r and r["trigger"] == t and r["ride"]["to"] == "0.7"
    sim = _ride_sim({"ride": True})
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "trainer_ahead", "steps": 1}
    r = sim.travel_to([0, 7], try_doors=True)
    assert r["resume"] == ("call travel_to again with the same target and try_doors=True and fight_trainers=True "
                           "to continue from here")


def test_routes_reach_a_prompt_door_on_a_solid_tile_by_its_front():
    """Final review (world 7): the plan was tried to the door tile itself, which a solid door with no warp refuses."""
    from pipeline.state.reader import MAP_OFFSET

    g = Graph(nodes=[node("8.1", 0), node("8.2", 0)],
              edges=[edge("8.1:0", "8.2:0", "script_warp", "prompt_door", at=(1, 0))])
    sim = Sim(pos=(3, 3), key="8.1")
    sim._travel_nav = Nav(g)
    labels = {"8.1": {(1, 1): 0, (1, 2): 0, (3, 3): 0}, "8.2": {(0, 0): 0}}
    sim._regions = lambda key: (labels[key], lambda i: f"{key}:{i}")
    sim.world = flat_world(8, 8)
    sim.world.grid[(0 + MAP_OFFSET) * sim.world.grid_width + 1 + MAP_OFFSET] = 1 << 10     # the door's tile is solid
    sim._watchers = lambda s, w, objects=None: []
    assert [r["map"] for r in sim._routes(["8.2"], sim.s)] == ["8.2"]


def test_an_invisible_object_on_the_only_way_is_no_path_from_the_live_grid_with_no_bump():
    """Live fault (Fortree): the live-grid leg walked into an invisible object (MOVEMENT_TYPE_INVISIBLE) on every call;
    it never leaves its tile, so it is a wall and the trip ends no_path, nothing walked."""
    from pipeline.state.reader import Obj
    from pipeline.world.mapdata import ObjectEvent

    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5) if x != 2])
    sim.world.map.objects = [ObjectEvent(local_id=6, graphics_id=1, x=2, y=2, elevation=0, script=0, flag_id=969,
                                         movement_type=0x4C)]
    sim.s.objects = [Obj(6, 2, 2, 0, 1, False)]
    r = sim.travel_to([0, 0])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == []


def test_every_field_yes_no_text_names_a_tool_that_answers_a_field_prompt():
    """Live fault: the ride hint, help("walking") and the prompt door said answer_prompt, which answers only battle
    prompts (and an Egg's) and refused Mr. Briney's YES/NO; choose(0) answered it."""
    import inspect

    from pipeline.exec import menus, naming
    from pipeline.exec.dialogue import DialogueMixin
    from pipeline.guide import TOPICS

    assert "prompt_open" in inspect.getsource(DialogueMixin.choose)          # choose answers an open field prompt
    field_texts = [inspect.getsource(TravelMixin.travel_to), inspect.getsource(TravelMixin._prompt_door),
                   inspect.getsource(Executor._not_walkable), inspect.getsource(menus.not_ours_hint),
                   TOPICS["walking"]["details"]["travel_to"]]
    for text in field_texts:
        assert "answer_prompt" not in text and "choose" in text, text[:80]
    assert "choose(0) out of one" in inspect.getsource(naming)


def test_a_ride_whose_giver_reads_hidden_is_not_walked_to_the_way_is_closed_until_it_is_offered():
    """Live fault (Dewford): flag 740 read set (Mr. Briney absent), yet the stop said 'not known clear' and the trip
    walked to face empty water."""
    sim = _ride_sim({"hide_flag": 740})
    flags = bytearray(200)
    flags[740 // 8] |= 1 << (740 % 8)
    sim.s.flags = bytes(flags)
    sim.flagset = {740}                                             # the gate view reads the same flag
    r = sim.travel_to([0, 8])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == [] and sim.interacts == []
    assert "not offered now" in r["hint"] and "not there" in r["hint"] and "closed until the ride is offered" in r["hint"]
    assert "not known clear" not in r["ride"]["condition"] and "reads set" in r["ride"]["condition"]


def test_a_warp_of_a_swapped_layout_is_open_only_when_its_condition_reads_so():
    var = {**edge("0.0:0", "0.1:0", "warp", at=(36, 6)), "var_gated": True}
    ok, why = GateView().check(var)
    assert not ok and "layout a map script swaps in" in why and "game variable" in why
    flagged = {**edge("0.0:0", "0.1:0", "warp", at=(36, 6)), "layout_flags": [{"flag": 5, "set": True}]}
    assert GateView(flag=lambda n: n == 5).check(flagged) == (True, None)
    ok, why = GateView(flag=lambda n: False).check(flagged)
    assert not ok and "flag 5 is set" in why


def test_a_battle_trigger_stop_resumes_by_walking_onto_that_tile_not_only_by_fighting_every_trainer():
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "trainer_ahead", "steps": 2, "hint": "x",
                                     "trigger": {"at": [15, 53], "kind": "scene", "battle": "trainer", "what": "w"}}
    r = sim.travel_to([0, 1])
    assert r["resume"].startswith("walk_to(15, 53) steps onto the trigger tile") and "fight_trainers=True" in r["resume"]


def test_a_mach_gate_opens_with_the_mach_bike_in_the_bag_and_acro_or_old_bike_gates_stay_closed_and_named():
    """D-207: the tools ride the Mach Bike only. An old graph's `bike` gate asks for a re-extract."""
    names = {707: "Mach Bike", 708: "Acro Bike"}
    mach = edge("0.0:0", "0.1:0", "gate", "mach", at=(3, 3))
    assert GateView(key_items={707}, item_names=names).check(mach) == (True, None)
    ok, why = GateView(key_items={708}, item_names=names).check(mach)
    assert not ok and "needs the Mach Bike in the bag" in why
    ok, why = GateView(key_items=None, item_names=names).check(mach)
    assert not ok and "bag is unread" in why
    ok, why = GateView(key_items={707, 708}, item_names=names).check(edge("0.0:0", "0.1:0", "gate", "acro", at=(3, 3)))
    assert not ok and "Acro Bike" in why and "only the Mach Bike" in why
    ok, why = GateView(key_items={707}, item_names=names).check(edge("0.0:0", "0.1:0", "gate", "bike", at=(3, 3)))
    assert not ok and "re-extract" in why


def test_a_cracked_floor_mach_gate_without_the_bike_closes_travel_with_no_path_naming_it():
    sim = Sim(pos=(0, 0))
    sim._travel_nav = Nav(Graph(nodes=[node("0.0", 0), node("0.0", 2)],
                                edges=[edge("0.0:0", "0.0:2", "gate", "mach", at=(5, 5))]), map_names=NAMES, areas=AREAS)
    r = sim.travel_to([0, 0, 6, 6])
    assert r["status"] == "failed" and r["reason"] == "no_path" and sim.walks == []
    assert r["closed"][0]["gate"] == "mach" and "Mach Bike" in r["closed"][0]["why"]


# map 0.7: a column x=2 between walls; floor (2,3)-(2,5) (region 0), a cracked floor (2,2), floor (2,1) (region 1), a
# wall (2,0). Map 0.8 is past region 1 (a warp at (2,1)).
RIDE_GRAPH = Graph(nodes=[node("0.7", 0), node("0.7", 1), node("0.8", 0)],
                   edges=[edge("0.7:0", "0.7:1", "gate", "mach", at=(2, 3)), edge("0.7:1", "0.7:0", "gate", "mach", at=(2, 1)),
                          edge("0.7:1", "0.8:0", "warp", at=(2, 1))])
RIDE_LABELS = {(2, 3): 0, (2, 4): 0, (2, 5): 0, (2, 1): 1}


def ride_world():
    from pipeline.world import behaviors as B
    from pipeline.world.mapdata import MapData
    from pipeline.world.world import World
    w, h, gw = 8, 6, 8 + 15
    grid = [0] * (gw * (h + 14))
    for x, y in [(1, y) for y in range(h)] + [(3, y) for y in range(h)] + [(2, 0)]:
        grid[(y + 7) * gw + x + 7] = 1 << 10
    grid[(2 + 7) * gw + 2 + 7] = 1                       # metatile 1: the cracked floor
    table = bytearray(1024)
    table[2] = B.MB_CRACKED_FLOOR
    return World(0, 7, w, h, grid, MapData(0, w, h, bytes(table), bytes(1024)), set())


def ride_sim(pos=(2, 4), riding=False, measured=True):
    sim = Sim(pos=pos, key="0.7")
    sim._travel_nav = Nav(RIDE_GRAPH, map_names={"0.7": "Sky Pillar", "0.8": "Sky Pillar"})
    sim._regions = lambda k: (RIDE_LABELS, lambda i: f"{k}:{i}")
    sim.world = ride_world()
    sim.riding, sim.bike_uses, sim.seqs = riding, [], []
    sim._bike_state = lambda: {"mach": sim.riding, "frame_counter": 0} if measured else None

    def use_bike(on):
        sim.bike_uses.append(on)
        sim.riding = on
        return {"status": "done", "reason": "got_on" if on else "got_off", "steps": 1}
    sim._use_bike = use_bike
    sim._watchers = lambda s, w, objects=None: []
    sim._step_triggers = lambda s: ({}, {})
    sim._gate_view = lambda s: GateView(set(s.badges), {}, lambda n: False, key_items={707},
                                        item_names={707: "Mach Bike"}, var=map_var(s))

    def press(seq):
        sim.seqs.append(seq)
        if sim.riding:      # held straight at full speed the bike crosses and stops at the wall: (2,1)
            sim.s.x, sim.s.y = 2, 1
        return 0
    sim.client = NS(press=press)
    return sim


def test_a_ride_leg_walks_to_the_run_up_gets_on_and_holds_one_direction_across_the_strip():
    """D-207: two run-up steps (bike.c: full speed from the third), one held press with no release until the bike stops
    at the wall past the cracked floor (field_tasks.c: a stop on a cracked floor drops you)."""
    from pipeline.exec.navigator import ride_frames
    sim = ride_sim()
    r = sim.travel_to([0, 7, 2, 1])
    assert (r["status"], r["reason"]) == ("done", "reached"), r
    assert sim.walks == [(2, 5, False)] and sim.bike_uses == [True] and len(sim.seqs) == 1
    seq = sim.seqs[0]
    assert {k.keys for k in seq} == {("Up",)} and all(k.release == 0 for k in seq[:-1])
    assert sum(k.hold for k in seq) >= ride_frames(4)
    assert r["legs"][0]["gate"] == "mach" and r["legs"][0]["result"] == "done/rode" and r["legs"][0]["bike"] == "riding"


def test_after_a_ride_the_bike_is_put_away_only_when_the_next_leg_walks():
    sim = ride_sim()
    r = sim.travel_to([0, 8])
    assert sim.bike_uses == [True, False] and r["legs"][0]["bike"] == "got off" and r["legs"][1]["kind"] == "warp"
    sim = ride_sim(riding=True)
    r = sim.travel_to([0, 7, 2, 1])
    assert sim.bike_uses == [] and r["legs"][0]["bike"] == "riding"       # on already: nothing used


def test_unmeasured_bike_bits_stop_the_ride_before_anything_is_pressed():
    sim = ride_sim(measured=False)
    r = sim.travel_to([0, 7, 2, 1])
    assert (r["status"], r["reason"]) == ("failed", "bike_state_unverified") and "resume" not in r
    assert sim.walks == [] and sim.seqs == [] and sim.bike_uses == [] and "mach_bike_bit" in r["hint"]


def test_a_ride_with_no_straight_run_up_is_refused_with_nothing_ridden():
    sim = ride_sim()
    sim._regions = lambda k: ({(2, 3): 0, (2, 1): 1}, lambda i: f"{k}:{i}")      # region 0 is one tile: no run-up
    r = sim.travel_to([0, 7, 2, 1])
    assert (r["status"], r["reason"]) == ("failed", "no_ride_line") and sim.seqs == [] and sim.bike_uses == []
    assert "ask_user" in r["hint"] and "D-208" in r["hint"] and "by hand" in r["hint"]


def test_a_walk_to_the_rides_start_that_changes_map_says_so_and_rides_nothing():
    """Round 6 live F3: the walk to the run-up took a ladder; the stop named a blocked line, not the map change."""
    sim = ride_sim()
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.8", (2, 5))
    r = sim.travel_to([0, 7, 2, 1])
    leg = r["legs"][0]
    assert leg["result"] == "interrupted/map_changed" and r["live_nodes"] == ["0.8:0"], r
    assert r["reason"] != "ride_line_blocked" and sim.seqs == [] and sim.bike_uses == []


def test_a_ride_that_ends_off_its_line_says_where():
    sim = ride_sim()
    sim.client = NS(press=lambda seq: sim.seqs.append(seq))       # the bike did not move (an unseen wall, say)
    r = sim.travel_to([0, 7, 2, 1])
    assert (r["status"], r["reason"]) == ("failed", "ride_short") and "(2, 5)" in r["hint"]


def test_the_live_grid_leg_keeps_a_closed_story_gates_object_tile_closed():
    """Live (Route 119): the stored graph closes the bridge by flag 890 (Aqua guards it shows; a script moves them), the
    live grid showed the tile free at the plan and the leg walked into a guard. The tile stays closed: no_path, naming
    the flag, nothing walked."""
    from pipeline.world.mapdata import ObjectEvent

    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5) if x != 2])
    sim._travel_nav = Nav(Graph(nodes=GYM.nodes, edges=GYM.edges + [edge("0.6:0", "0.6:1", "gate", "flag_clear:890",
                                                                          at=(2, 1))]), map_names=NAMES, areas=AREAS)
    sim.world.map.objects = [ObjectEvent(local_id=24, graphics_id=1, x=2, y=2, elevation=0, script=0, flag_id=890,
                                         movement_type=10)]
    r = sim.travel_to([0, 0])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == []
    assert "flag 890" in r["hint"]


def test_a_bump_into_an_object_a_story_flag_hides_names_the_flag():
    from pipeline.world.mapdata import ObjectEvent

    sim = Sim()
    sim.world.map.objects = [ObjectEvent(local_id=24, graphics_id=1, x=2, y=2, elevation=0, script=0, flag_id=890,
                                         movement_type=10)]
    sim.on_walk = lambda sim, x, y: {"status": "failed", "reason": "blocked", "steps": 3, "hint": "object local id 24 at "
                                     "(2,2) was in the way", "blocked": [[2, 1, "down"]],
                                     "blocked_by": [{"local_id": 24, "at": [2, 2]}]}
    r = sim.travel_to([0, 1])
    assert r["closed"][0]["gate"] == "flag_clear:890" and "flag 890" in r["hint"]
    flags = bytearray(200)
    flags[890 // 8] |= 1 << (890 % 8)
    sim.s.flags = bytes(flags)
    r = sim.travel_to([0, 1])
    assert "reads set" in r["closed"][0]["why"] and "map is loaded again" in r["hint"]


def test_a_building_resolves_by_its_first_words():
    """World live fault 7: "Devon Corp" names "Rustboro City: Devon Corporation" (no word equals "Corp")."""
    sim = Sim()
    sim._travel_nav.map_names = {**sim._travel_nav.map_names, "0.1": "Rustboro City: Devon Corporation"}
    assert sim._travel_nav.resolve("Devon Corp")["maps"] == {"0.1"}
    assert sim._travel_nav.resolve("Rustboro City Devon Corp")["maps"] == {"0.1"}
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.1", (1, 1)) if (x, y) == (3, 3) else None
    assert sim.travel_to("Devon Corp")["status"] == "done"


def test_two_buildings_with_the_same_first_words_are_both_offered():
    nv = nav()
    nv.map_names = {**nv.map_names, "0.1": "Rustboro City: Devon Corporation",
                    "0.4": "Rustboro City: Devon Corporate Annex"}
    both = ["Rustboro City: Devon Corporate Annex", "Rustboro City: Devon Corporation"]
    r = nv.resolve("Devon Corp")
    assert "error" in r and r["did_you_mean"] == both
    r = nv.resolve("Devon")               # a whole word in both: the word rule already lists them
    assert "error" in r and r["candidates"] == both


# -- an extra ride (a per-ROM file: the cable car) goes through the same ride stop ---------------------------
def test_a_ride_from_the_per_rom_file_stops_at_its_attendant_like_any_ride():
    from pipeline.world.graph import build_graph_from_sources, map_regions
    from tests.test_world_graph import _cable, _stations

    up, down = _stations()
    g = build_graph_from_sources([up, down], extra=[_cable()])
    sim = Sim(pos=(1, 3))
    sim.s.flags = bytes(200)
    sim._travel_nav = Nav(g, map_names={"0.0": "Station", "0.1": "Summit station"})
    regions = {s.key: map_regions(s) for s in (up, down)}
    sim._regions = lambda key: regions[key]
    r = sim.travel_to([0, 1])
    assert (r["status"], r["reason"]) == ("interrupted", "ride"), r
    assert sim.walks == [(1, 2, False)] and sim.interacts == [] and sim.chooses == []
    ride = r["ride"]
    assert (ride["map"], ride["at"], ride["stand"], ride["face"], ride["to"]) == ("0.0", [1, 1], [1, 2], "up", "0.1")
    assert "condition" not in ride and "never rides" in r["hint"]


def test_a_cut_word_never_picks_one_of_several_places():
    """Review of 24d63cd: "cav" named one cave of five; a cut word is a choice list, a cut number matches nothing."""
    nv = nav()
    nv.map_names = {**nv.map_names, "0.1": "Cave Of Origin", "0.3": "Granite Cave",
                    "0.4": "Oldale Town: building (door at 39,29)"}
    r = nv.resolve("cav")
    assert "error" in r and r["did_you_mean"] == ["Cave Of Origin", "Granite Cave"]
    assert nv.resolve("granite ca")["maps"] == {"0.3"}
    r = nv.resolve("building door at 3")
    assert "maps" not in r and r["error"] == "unknown place 'building door at 3'"


# -- Task 15 (round 5): doors, rides and swapped layouts are judged by the game's variables when they can be read
def _vars(by):
    import struct
    b = bytearray(0x200)
    for n, v in by.items():
        struct.pack_into("<H", b, 2 * (n - 0x4000), v)
    return bytes(b)


def test_a_prompt_door_on_a_variable_is_open_or_closed_by_its_read_value_and_unknown_only_unread():
    door = {**edge("8.1:0", "8.1:1", "script_warp", "prompt_door", at=(7, 105)),
            "needs": [{"var": 0x4085, "op": ">=", "value": 6}]}
    gates = GateView(var=lambda n: 6)
    assert gates.check(door) == (True, None) and gates.unknown_doors([door]) == []
    gates = GateView(var=lambda n: 2)
    assert gates.check(door) == (False, "the door at (7, 105) of map 8.1 opens only while game variable 0x4085 >= 6 "
                                        "(it reads 2)")
    assert gates.unknown_doors([door]) == []
    assert GateView().unknown_doors([door]) == [{"map": "8.1", "at": [7, 105], "needs": [
        "while game variable 0x4085 >= 6 (not readable: tried at the door)"]}]


def test_a_swapped_layouts_warp_follows_its_var_when_and_a_temporary_variable_stays_unknown():
    when = [[{"var": 0x405E, "op": ">=", "value": 4}, {"flag": 5, "set": True}], [{"var": 0x405E, "op": "<", "value": 2}]]
    warp = {**edge("0.46:0", "24.77:0", "warp", at=(36, 6)), "var_gated": True, "var_when": when}
    assert GateView(var=lambda n: 4, flag=lambda n: True).check(warp) == (True, None)
    assert GateView(var=lambda n: 1).check(warp) == (True, None)             # the second path holds
    ok, why = GateView(var=lambda n: 3, flag=lambda n: True).check(warp)
    assert not ok and "variable 0x405e is at least 4 and while flag 5 is set or while variable 0x405e is below 2" in why
    assert "reads otherwise now" in why
    ok, why = GateView(var=lambda n: 4, flag=lambda n: None).check(warp)    # the flag unread: not known open
    assert not ok and "can not be read" in why
    ok, why = GateView(var=lambda n: 4).check({k: v for k, v in warp.items() if k != "var_when"})
    assert not ok and "can not be read" in why                                # an old graph: as before
    from pipeline.exec.navigator import map_var
    s = GameState(frame=0, mode="overworld", map_group=0, map_num=46, x=0, y=0)
    s.vars = _vars({0x4001: 9})
    temp = {**warp, "var_when": [[{"var": 0x4001, "op": "==", "value": 9}]]}
    assert not GateView(var=map_var(s)).check(temp)[0]                       # a temporary variable: never judged


def test_a_ride_offered_by_its_variable_has_no_doubt_and_one_not_offered_is_no_path_with_the_ride():
    ride = {"var_gated": True, "var_when": [[{"var": 0x405E, "op": ">=", "value": 4}]]}
    sim = _ride_sim(ride)
    sim.s.vars = _vars({0x405E: 4})
    r = sim.travel_to([0, 8])
    assert r["reason"] == "ride" and "condition" not in r["ride"]
    sim = _ride_sim(ride)
    sim.s.vars = _vars({0x405E: 1})
    r = sim.travel_to([0, 8])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == [] and r["ride"]["to"] == "0.7"
    assert "not offered now" in r["hint"] and "variable 0x405e is at least 4" in r["hint"]
    assert "variable condition does not hold now" in r["hint"]
    assert "story flag None" not in r["hint"] and "not there" not in r["hint"] and "giver" not in r["hint"]
    r = _ride_sim(ride).travel_to([0, 8])                                    # unread: today's doubt
    assert r["reason"] == "ride" and "can not be read" in r["ride"]["condition"]


def test_a_trigger_stop_on_a_same_map_walk_leg_has_a_resume():
    """Round 4 live re-check N4: travel_to([0,25,34,62]) on Route 110 stopped at the rival trigger with no resume."""
    sim = Sim()
    sim.on_walk = lambda sim, x, y: {"status": "interrupted", "reason": "trainer_ahead", "steps": 2, "hint": "x",
                                     "trigger": {"at": [1, 0], "kind": "scene", "battle": "trainer", "what": "w"}}
    r = sim.travel_to([0, 0, 2, 0])
    assert r["reason"] == "trainer_ahead" and r["trigger"]["at"] == [1, 0]
    assert r["resume"].startswith("walk_to(1, 0) steps onto the trigger tile") and "fight_trainers=True" in r["resume"]


def test_a_warp_the_live_grid_does_not_reach_names_its_own_gate_and_surf_never_every_gate_open():
    """Round 4 live re-check N3 (Sky Pillar): no_path said "even with every gate open" with an empty `closed` while the
    variable-gated door was the way (and Surf, which the party lacks, to reach it)."""
    door = {**edge("0.6:1", "0.0:0", "warp", at=(2, 4)), "var_gated": True}
    g = Graph(nodes=[node("0.6", 0), node("0.6", 1, "water"), node("0.0", 0)], edges=[door])
    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5)])
    sim._travel_nav = Nav(g, map_names=NAMES, areas=AREAS)
    sim.hm = {"Surf": False}
    r = sim.travel_to([0, 0])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == []
    assert [c["gate"] for c in r["closed"]] == ["var_gated", "surf"] and "every gate open" not in r["hint"]
    assert "can not be read" in r["hint"] and "Surf needs its HM" in r["hint"]
    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5)])
    sim._travel_nav = Nav(Graph(nodes=g.nodes, edges=[{**door, "var_when": [[{"var": 0x405E, "op": ">=", "value": 4}]]}]),
                          map_names=NAMES, areas=AREAS)
    sim.hm = {"Surf": False}
    sim.s.vars = _vars({0x405E: 4})                                          # read open: only Surf closes it
    assert [c["gate"] for c in sim.travel_to([0, 0])["closed"]] == ["surf"]
    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5)])
    lf = {k: v for k, v in door.items() if k != "var_gated"} | {"layout_flags": [{"flag": 9, "set": True}]}
    sim._travel_nav = Nav(Graph(nodes=g.nodes, edges=[lf]), map_names=NAMES, areas=AREAS)
    sim.hm = {"Surf": True}
    r = sim.travel_to([0, 0])
    assert [c["gate"] for c in r["closed"]] == ["layout_flags"] and "None" not in r["hint"]


def _hidden(*ns):
    flags = bytearray(200)
    for n in ns:
        flags[n // 8] |= 1 << (n % 8)
    return bytes(flags)


def test_a_ride_not_offered_now_is_never_planned_over_another_ride_takes_its_place():
    """Fix wave round 5, item 2 (live fault 3): GateView opened every ride, so the plan could pick one whose giver
    reads hidden and walk toward it."""
    sim = _ride_sim({"hide_flag": 740}, [{**edge("0.0:0", "0.7:0", "script_warp", "story", at=(0, 3)), "ride": True}])
    sim.s.flags, sim.flagset = _hidden(740), {740}
    r = sim.travel_to([0, 7])
    assert (r["status"], r["reason"]) == ("interrupted", "ride") and r["ride"]["at"] == [0, 3], r
    ok, why = GateView(flag=lambda n: n == 740, rides=True).check(sim._nav().graph.edges[0])
    assert not ok and "not offered now" in why


def test_a_ride_not_offered_now_behind_a_warp_is_no_path_before_any_step_naming_the_ride_once():
    """Live fault 3: from Mr. Briney's cottage the trip walked out of the door toward Route 104's sail (not offered),
    then failed; the text also said "not offered now: it is not offered now"."""
    ride = {"var_gated": True, "var_when": [[{"var": 0x408E, "op": "==", "value": 1}]]}
    sim = _ride_sim(ride, [edge("0.9:0", "0.0:0", "warp", at=(1, 1))])
    sim._travel_nav = Nav(Graph(nodes=[*sim._nav().graph.nodes, node("0.9", 0)], edges=sim._nav().graph.edges),
                          map_names={"0.0": "Port", "0.7": "Isle", "0.8": "Isle", "0.9": "Cottage"})
    labels = sim._regions
    sim._regions = lambda key: ({(0, 0): 0, (1, 1): 0}, lambda i: f"{key}:{i}") if key == "0.9" else labels(key)
    warp_to(sim, "0.9", (0, 0))
    sim.s.vars = _vars({0x408E: 2})
    r = sim.travel_to([0, 7])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == [] and r["ride"]["to"] == "0.7", r
    assert r["hint"].count("not offered now") == 1 and "variable 0x408e is 1" in r["hint"]


def test_source_for_builds_a_map_from_the_layout_the_graph_stored_so_region_ids_match():
    """Review focus 5 of item 319: the stored layout moves the door to another region than the base layout's; the
    leg planned on _regions starts from the graph's own node."""
    from pipeline.world.graph import build_graph
    from tests.test_world_graph import layout_swap_rom

    rom, profile, maps = layout_swap_rom(every_path=True)
    g = build_graph(rom, profile, maps)
    (door,) = [e for e in g.edges if e["kind"] == "warp" and e["map"] == "0.0"]

    class T(TravelMixin):
        pass

    t = T()
    t.rom, t.profile, t._map_infos, t._travel_nav = rom, profile, maps, Nav(g)
    assert t._source_for("0.0").md.map_layout_id == 2
    label, nid = t._regions("0.0")
    assert nid(label[(3, 0)]) == door["from"]
    base = T()
    base.rom, base.profile, base._map_infos, base._travel_nav = rom, profile, maps, Nav(Graph(nodes=g.nodes, edges=g.edges))
    label, nid = base._regions("0.0")
    assert base._source_for("0.0").md.map_layout_id == 1 and nid(label[(3, 0)]) != door["from"]


def test_a_flag_gate_hint_names_the_tile_a_script_moves_the_object_to():
    moved = {"map": "9.0", "local_id": 1, "at": [5, 5], "moved_to": [[4, 107]]}
    row = dict(SETTERS["setters"]["882"][0], moved_to=[[4, 107]])
    s = {"hide_flag_of": {"882": [moved]}, "setters": {"882": [row]}}
    e = edge("9.0:0", "9.0:1", "gate", "flag_clear:882", at=(4, 106))
    ok, why = GateView(setters=s).check(e)
    assert not ok and why.count("which a script of its map moves to (4,107)") == 2, why
    assert "talking to object 1 at 9.0 (5,5), which a script of its map moves to (4,107)" in why
    assert why.endswith("from the gate tile (4,106), facing down"), why      # faced from the moved tile, not the template
    plain = GateView(setters=SETTERS).check(edge("9.0:0", "9.0:1", "gate", "flag_clear:882", at=(5, 5)))[1]
    assert "moves to" not in plain


def _ledge_sim():
    """Map 0.0: a north land (y 0..2) and a south land (y 3..4) with a ledge between; the graph records only the
    ledge's first top tile, at=(3, 2). Player at (0, 0)."""
    g = Graph(nodes=[node("0.0", 0), node("0.0", 1)],
              edges=[edge("0.0:0", "0.0:1", "gate", "ledge", at=(3, 2))])
    labels = {"0.0": {**{(x, y): 0 for x in range(6) for y in range(3)}, **{(x, y): 1 for x in range(3, 6) for y in (3, 4)}}}
    sim = Sim(pos=(0, 0))
    sim._travel_nav = Nav(g)
    sim._regions = lambda key: (labels[key], lambda i: f"{key}:{i}")
    return sim


def test_a_ledge_leg_whose_recorded_tile_is_behind_an_object_is_crossed_by_another_hop():
    """note 443 (Jagged Pass): a beaten Hiker in a 1-tile corridor to the edge's `at` tile; another hop was open."""
    from pipeline.exec.executor import _why_unreachable
    from pipeline.state.reader import MAP_OFFSET
    w = flat_world(8, 3)
    for x in range(8):
        for y in (0, 2):
            w.grid[(y + MAP_OFFSET) * w.grid_width + x] = 1 << 10
    sim = _ledge_sim()
    sim.on_walk = lambda sim, x, y: ({"status": "failed", "reason": "unreachable", "steps": 0, "hint": _why_unreachable(
        w, (x, y), False, False, start=(0, 1), start_elev=0, objects=[Obj(9, 3, 1, 0, 0, False)])}
        if (x, y) == (3, 2) else None)
    r = sim.travel_to([0, 0, 4, 4])
    assert r["status"] == "done" and r["reason"] == "reached"
    assert (3, 2, False) not in sim.walks                     # the edge's own `at` tile is no longer walked first
    assert sim.walks[0][:2] == (3, 3) and sim.walks[-1][:2] == (4, 4)
    assert r["legs"][0]["gate"] == "ledge" and r["legs"][0]["result"] == "done/reached"


def test_a_far_side_tile_an_object_stands_on_is_skipped_for_the_next():
    sim = _ledge_sim()
    sim.on_walk = lambda sim, x, y: ({"status": "failed", "reason": "occupied", "steps": 0, "occupied": {"local_id": 9, "at": [x, y]},
                                      "hint": f"object local id 9 stands on ({x},{y})"} if (x, y) == (3, 3) else None)
    e = sim._travel_nav.graph.edges[0]
    r = sim._do_edge(sim._travel_nav, e, sim._state(), sim.world, True, {"needed_legs": []}, {"leg": 1})
    assert r["status"] == "done" and sim.walks[:2] == [(3, 3, False), (4, 3, False)]


def test_a_ledge_leg_with_every_hop_blocked_says_object_in_the_way_naming_the_object_and_tile():
    from pipeline.exec.executor import _why_unreachable
    from pipeline.state.reader import MAP_OFFSET
    w = flat_world(8, 3)
    for x in range(8):
        for y in (0, 2):
            w.grid[(y + MAP_OFFSET) * w.grid_width + x] = 1 << 10
    why = _why_unreachable(w, (6, 1), False, False, start=(0, 1), start_elev=0, objects=[Obj(9, 3, 1, 0, 0, False)])
    assert why == "object local id 9 at (3,1) is in the way"
    sim = _ledge_sim()
    sim.on_walk = lambda sim, x, y: {"status": "failed", "reason": "unreachable", "steps": 0, "hint": why}
    r = sim.travel_to([0, 0, 4, 4])
    assert r["status"] == "failed" and r["reason"] == "unreachable"
    assert "object local id 9 at (3,1) is in the way" in r["hint"]
    assert len(sim.walks) > 1                                 # every near far-side tile was tried before giving up


def test_a_ledge_leg_with_nothing_in_the_way_still_crosses():
    sim = _ledge_sim()
    r = sim.travel_to([0, 0, 4, 4])
    assert r["status"] == "done" and sim.walks == [(3, 3, False), (4, 4, False)]


def test_a_ledge_leg_walk_keeps_avoid_grass_fight_trainers_and_detour_limit():
    sim = _ledge_sim()
    seen = []

    def walk(x, y, *, avoid_grass=True, max_steps=200, swim=False, fight_trainers=False, confirm=True, detour_limit=1.5):
        seen.append((avoid_grass, fight_trainers, detour_limit))
        sim.s.x, sim.s.y = x, y
        return {"status": "done", "reason": "reached", "steps": 1}
    sim.walk_to = walk
    sim.travel_to([0, 0, 4, 4], avoid_grass=False, fight_trainers=True, detour_limit=None)
    assert seen and set(seen) == {(False, True, None)}
    seen.clear()
    sim.s.x, sim.s.y = 0, 0
    sim.travel_to([0, 0, 4, 4])
    assert seen and set(seen) == {(True, False, 1.5)}


# -- on_wild="run" (notes 428, 437): run from a wild battle the rules judge no area's one chance
def wild_sim(verdict="area_used", shiny=False, fmt="single", run_reason="ran", walks_into_battle=1):
    """A Sim whose first walk meets a wild battle; `_part` is the recorder, judging it `verdict` (None: unjudged)."""
    sim = Sim()
    sim.parts, sim.turns = [], []
    met = {"n": 0}

    def on_walk(sim, x, y):
        if met["n"] < walks_into_battle:
            met["n"] += 1
            sim.s.x, sim.s.y = met["n"], 0           # met a step or two along the way
            sim.s.mode, sim.s.battle_format = "battle", fmt
            sim.s.enemy_party = [NS(species=261, level=4, shiny=shiny, nickname="", hp=15, max_hp=15, status=0)]
            return {"status": "interrupted", "reason": "battle", "steps": 1}
        return warp_to(sim, "0.1", (1, 1)) if (x, y) == (3, 3) else None

    def part(tool, args, r, preview=None):
        sim.parts.append(tool)
        return {"verdict": verdict} if tool == "travel_to" and verdict else {}

    def battle_turn(act):
        sim.turns.append(act)
        if act.get("run"):
            if run_reason != "ran":
                return {"status": "failed", "reason": run_reason, "hint": "Can't escape!"}
            sim.s.mode, sim.s.enemy_party, sim.s.battle_format = "overworld", None, None
        return {"status": "done", "reason": "ran" if act.get("run") else "turn"}
    sim.on_walk, sim._part, sim.battle_turn = on_walk, part, battle_turn
    sim._species = lambda: {"261": {"name": "Poochyena"}}
    return sim


@pytest.mark.parametrize("verdict", ["area_used", "dupe", "not_counted"])
def test_on_wild_run_runs_from_a_wild_battle_that_uses_no_area_and_the_trip_completes(verdict):
    sim = wild_sim(verdict)
    r = sim.travel_to([0, 1], on_wild="run")
    assert (r["status"], r["reason"]) == ("done", "reached")
    assert sim.turns == [{"run": True}]
    assert r["wild_runs"] == [{"species": "Poochyena", "level": 4, "area": "Oldale Town", "verdict": verdict}]
    assert "wild_not_run" not in r and sim.walks[-1] == (3, 3, False)


def test_on_wild_run_lists_every_battle_run_from():
    sim = wild_sim(walks_into_battle=2)
    r = sim.travel_to([0, 1], on_wild="run")
    assert r["status"] == "done" and len(r["wild_runs"]) == 2 and len(sim.turns) == 2


@pytest.mark.parametrize("verdict,why", [
    ("new_encounter", "judged this battle new_encounter"),        # a counted encounter: the area's one chance
    (None, "unjudged"),                                         # no wild encounter read, e.g. a trainer battle
])
def test_on_wild_run_stops_on_a_counted_or_unjudged_battle(verdict, why):
    sim = wild_sim(verdict)
    r = sim.travel_to([0, 1], on_wild="run")
    assert (r["status"], r["reason"]) == ("interrupted", "battle") and why in r["wild_not_run"]
    assert sim.turns == [] and "wild_runs" not in r and sim.s.mode == "battle"


@pytest.mark.parametrize("shiny", [True, None])
def test_on_wild_run_never_runs_from_a_shiny_or_an_unread_shiny_flag(shiny):
    sim = wild_sim(shiny=shiny)
    r = sim.travel_to([0, 1], on_wild="run")
    assert r["reason"] == "battle" and "shiny" in r["wild_not_run"] and sim.turns == []


def test_on_wild_run_never_runs_from_a_double():
    sim = wild_sim(fmt="double")
    r = sim.travel_to([0, 1], on_wild="run")
    assert r["reason"] == "battle" and "not a single battle" in r["wild_not_run"] and sim.turns == []


def test_on_wild_run_without_a_recorder_stops():
    sim = wild_sim()
    sim._part = lambda tool, args, r, preview=None: None       # no recorder: nothing judged
    r = sim.travel_to([0, 1], on_wild="run")
    assert r["reason"] == "battle" and "unjudged" in r["wild_not_run"] and sim.turns == []


def test_on_wild_run_a_failed_run_stops_with_why_and_leaves_the_battle_open():
    sim = wild_sim(run_reason="cant_escape")
    r = sim.travel_to([0, 1], on_wild="run")
    assert (r["status"], r["reason"]) == ("interrupted", "battle") and "wild_runs" not in r
    assert "running failed" in r["wild_not_run"] and "cant_escape" in r["wild_not_run"]
    assert "Can't escape" in r["wild_not_run"] and sim.s.mode == "battle"


def test_on_wild_default_stop_does_not_judge_or_run():
    sim = wild_sim()
    r = sim.travel_to([0, 1])
    assert (r["status"], r["reason"]) == ("interrupted", "battle") and "again" in r["resume"]
    assert sim.parts == [] and sim.turns == [] and "wild_not_run" not in r and "wild_runs" not in r


def test_a_bad_on_wild_fails_before_anything_is_pressed():
    sim = wild_sim()
    r = sim.travel_to([0, 1], on_wild="fight")
    assert (r["status"], r["reason"]) == ("failed", "bad_on_wild") and "nothing was pressed" in r["hint"]
    assert sim.walks == [] and sim.turns == [] and sim.parts == []


# -- D-290: a still object on the only live way is named (blocked_by)
def _doorway_sim(movement_type=8, rows=None):
    """Gym 0.6 walled on row 2 but (2, 2), where object 3 stands (template `movement_type`); exit warp (2, 4)."""
    from pipeline.world.mapdata import ObjectEvent

    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5) if x != 2])
    sim.world.map.objects = [ObjectEvent(local_id=3, graphics_id=20, x=2, y=2, elevation=0, script=0, flag_id=0,
                                         movement_type=movement_type)]
    sim.s.objects = [Obj(3, 2, 2, 0, 20, False)]
    if rows is not None:
        sim.room_objects = lambda s: rows
    return sim


def test_a_still_trainer_on_the_only_way_is_no_path_naming_it_and_where_to_talk_from():
    sim = _doorway_sim(rows=[{"id": 3, "at": [2, 2], "kind": "trainer", "trainer": "May", "beaten": False}])
    r = sim.travel_to([0, 0])
    assert (r["status"], r["reason"]) == ("failed", "no_path")
    assert r["blocked_by"] == [{"local_id": 3, "name": "May", "kind": "trainer", "at": [2, 2], "talk_from": [2, 1],
                                "facing": "down", "beaten": False}]
    assert ("the way is blocked by May at (2, 2) (trainer, not beaten: talking starts a battle): talk to them (interact facing down from (2, 1)) or they may move "
            "after a story event") in r["hint"]
    assert sim.walks == [] and sim.interacts == [] and sim.buttons == []      # nothing pressed


def test_a_beaten_still_trainer_is_named_beaten_in_blocked_by_and_hint():
    r = _doorway_sim(rows=[{"id": 3, "at": [2, 2], "kind": "trainer", "trainer": "May", "beaten": True}]).travel_to([0, 0])
    assert r["blocked_by"][0]["beaten"] is True
    assert "the way is blocked by May at (2, 2) (trainer, beaten): talk to them" in r["hint"]
    assert "starts a battle" not in r["hint"]


def test_a_still_trainer_with_beaten_unread_says_unknown():
    for row in ({"id": 3, "at": [2, 2], "kind": "trainer", "trainer": "May"},
                {"id": 3, "at": [2, 2], "kind": "trainer", "trainer": "May", "beaten": None}):
        r = _doorway_sim(rows=[row]).travel_to([0, 0])
        assert r["blocked_by"][0].get("beaten") is None
        assert ("the way is blocked by May at (2, 2) (trainer, beaten unknown: talking may start a battle): "
                "talk to them") in r["hint"]


def test_a_still_non_trainer_npc_has_no_beaten_and_the_plain_hint():
    r = _doorway_sim(rows=[{"id": 3, "at": [2, 2], "kind": "npc"}]).travel_to([0, 0])
    assert "beaten" not in r["blocked_by"][0]
    assert ("the way is blocked by object local id 3 (npc) at (2, 2): talk to them (interact facing down from (2, 1)) "
            "or they may move after a story event") in r["hint"]
    assert "trainer" not in r["hint"]


def test_a_still_object_without_room_rows_is_named_by_local_id():
    r = _doorway_sim().travel_to([0, 0])
    assert r["blocked_by"][0]["name"] == "object local id 3" and r["blocked_by"][0]["kind"] is None
    r = _doorway_sim(rows=[{"id": 3, "at": [2, 2], "kind": "npc"}]).travel_to([0, 0])
    assert r["blocked_by"][0]["name"] == "object local id 3 (npc)" and r["blocked_by"][0]["kind"] == "npc"


def test_a_way_closed_by_a_wall_names_no_blocker():
    sim = _gym_sim((2, 0), SPLIT, walls=[(x, 2) for x in range(5)])
    r = sim.travel_to([0, 0])
    assert r["reason"] == "no_path" and not r.get("blocked_by") and "blocked by" not in r["hint"]


def test_a_moving_npc_on_the_way_is_not_a_still_blocker():
    sim = _doorway_sim(movement_type=2)              # WANDER_AROUND: not a wall for the planner
    r = sim.travel_to([0, 0])
    assert r["status"] == "done" and not r.get("blocked_by")
    assert sim._still_blockers(sim._travel_nav, sim.s, sim.world, [[2, 4]], None) == []


# -- D-337: a waterfall down needs no Waterfall; the "can learn" HM rule
def _falls_sim(pos, hm):
    """Map 0.0: the pool above (0.0:0, (2, 0)), a waterfall (2, 1)-(2, 3), the pool below (0.0:1, (2, 4)-(2, 5))."""
    from pipeline.world import behaviors as B
    falls = {(2, 1), (2, 2), (2, 3)}
    g = Graph(nodes=[node("0.0", 0, "water"), node("0.0", 1, "water")],
              edges=[{**edge("0.0:0", "0.0:1", "gate", "waterfall", at=(2, 0)), "down": True},
                     edge("0.0:1", "0.0:0", "gate", "waterfall", at=(2, 4))])
    sim = Sim(pos=pos, badges=(5, 8), hm=hm)
    sim._travel_nav = Nav(g)
    sim._regions = lambda key: ({(2, 0): 0, (2, 4): 1, (2, 5): 1}, lambda i: f"{key}:{i}")
    sim.world = NS(map=NS(objects=[], warps=[], connections=[], map_type=0), width=8, height=8,
                   in_bounds=lambda x, y: 0 <= x < 8 and 0 <= y < 8,
                   behavior=lambda x, y: B.MB_WATERFALL if (x, y) in falls else B.MB_OCEAN_WATER)
    return sim


def test_down_a_waterfall_is_surfed_with_no_field_move_and_no_hm():
    sim = _falls_sim((2, 0), {"Surf": True, "Waterfall": False})
    r = sim.travel_to([0, 0, 2, 5])
    assert r["status"] == "done" and sim.interacts == [] and sim.chooses == []
    assert sim.walks == [(2, 4, True), (2, 5, True)]


def test_up_a_waterfall_faces_it_and_uses_the_field_move():
    sim = _falls_sim((2, 4), {"Surf": True, "Waterfall": True})
    sim.dialog = ("It's a large waterfall. Would you like to use WATERFALL?", True)
    sim.after_choose = lambda: setattr(sim.s, "y", 0)
    r = sim.travel_to([0, 0, 2, 0])
    assert r["status"] == "done" and sim.interacts == ["up"] and sim.chooses == [0]
    assert not _falls_sim((2, 4), {"Surf": True, "Waterfall": False}).travel_to([0, 0, 2, 0])["status"] == "done"


def test_the_can_learn_rule_needs_the_hm_and_a_member_that_can_learn_it():
    from pipeline.rom.field_moves import field_move_rule
    e = edge("0.0:0", "0.0:1", "gate", "waterfall", at=(2, 4))
    view = lambda can, hm=True: GateView(badges={8}, hm={"Waterfall": hm}, rule="hm_can_learn",  # noqa: E731
                                         party_can={"Waterfall": can})
    assert view(True).check(e) == (True, None)
    assert "none in the party can" in view(False).check(e)[1]
    assert "unknown" in view(None).check(e)[1]
    assert "needs its HM in the bag" in view(True, hm=False).check(e)[1]
    fm = {"rule": "hm_in_bag", "badges": {"Waterfall": 8}}
    assert [field_move_rule(NS(mechanics={"field_moves": {**fm, **x}})) for x in
            ({}, {"unlearned_hm_use": False}, {"unlearned_hm_use": True})] == ["hm_in_bag", "hm_in_bag", "hm_can_learn"]


def test_the_gate_view_reads_who_can_learn_the_hm_from_the_learnsets(monkeypatch):
    import pipeline.state.bag as bag
    sim = _falls_sim((2, 4), {})
    sim.profile = NS(mechanics={"field_moves": {"rule": "hm_in_bag", "badges": {"Waterfall": 8},
                                                "unlearned_hm_use": True}})
    sim._item_table = lambda: {300: {"id": 300, "name": "HM07", "pocket": "TM/HM", "tm_move_name": "Waterfall",
                                     "tm_move": 127}}
    monkeypatch.setattr(bag, "read_bag", lambda c, p, i: {"TM/HM": [{"id": 300}]})
    monkeypatch.setattr(bag, "pocket_flags", lambda p: {})
    st = sim._state()
    st.party = [NS(is_egg=False, moves=[33], species=55)]
    for ls, can in (({"55": {"tm": [127]}}, True), ({"55": {"tm": [15]}}, False), ({}, None)):
        sim._fly_learnsets = lambda ls=ls: ls
        g = TravelMixin._gate_view(sim, st)
        assert (g.rule, g.party_can["Waterfall"], g.hm["Waterfall"]) == ("hm_can_learn", can, True)


def _rock_sim(gone: bool):
    """The cut gate of GRAPH as a rock_smash gate (H&S: no YES/NO, field_move_scripts_hns.inc:77); A smashes the rock
    (its object goes) when `gone`."""
    from pipeline.world.graph import Graph as G
    sim = Sim(pos=(5, 5), badges=(1, 3), hm={"Rock Smash": True}, objects=list(TREE))
    sim._travel_nav = Nav(G(nodes=GRAPH.nodes, edges=[{**e, "gate": "rock_smash"} if e["gate"] == "cut" else e
                                                      for e in GRAPH.edges]),
                          obstacles={0xAB: "rock_smash"}, map_names=NAMES, areas=AREAS)
    sim.client = NS(advance=lambda n: None)
    sim.dialog = ("Kit used Rock Smash!", False)
    plain = sim.interact

    def interact(direction=None, button="A"):
        r = plain(direction, button)
        sim.s.mode = "overworld"
        if gone:
            sim.s.objects = []
        return r
    sim.interact = interact
    return sim


def test_rock_smash_checks_the_encounter_and_a_promptless_smash_is_done():
    """D-538: an unused area's rock_smash table stops the trip before the press; confirmed (or no table), the smash
    runs, and with no prompt the rock gone is done, not field_move_refused."""
    sim = _rock_sim(gone=True)
    sim._no_table = lambda s, m: False
    sim._encounter_why = lambda s, confirm, m: None if confirm else f"encounter_at_risk: {m} unused"
    r = sim.travel_to([0, 0, 6, 5])
    assert (r["reason"], r["hint"], sim.interacts) == ("encounter_at_risk", "rock_smash unused", [])
    r = sim.travel_to([0, 0, 6, 5], confirm=True)
    assert sim.interacts == ["right"] and sim.chooses == [] and r["status"] == "done", r
    sim = _rock_sim(gone=False)
    sim._no_table = lambda s, m: True          # no table: no check; the rock stays (no badge): refused as before
    sim._encounter_why = lambda *a: pytest.fail("checked a map with no rock_smash table")
    assert sim.travel_to([0, 0, 6, 5])["reason"] == "field_move_refused"


# -- movement plans on the live grid of the map the player is on (Mauville Gym floor switch, notes 623/630/638)
def _live_map_sim(pos, rom_walls, live_walls):
    """Gym 0.6 (5x5, exit warp (2,4)) with the REAL region lookup: `_source_for` is the ROM grid (`rom_walls` are walls
    in it), the world in memory is the live grid (`live_walls`; a script's setmetatile made them differ)."""
    from pipeline.state.reader import MAP_OFFSET
    from pipeline.world.graph import MapSource

    sim = _gym_sim(pos, {}, walls=live_walls)
    rom_grid = [(1 << 10) if (x, y) in rom_walls else 0 for y in range(5) for x in range(5)]
    sim._source_for = lambda key: MapSource(key, sim.world.map, rom_grid)
    sim._regions = lambda key: TravelMixin._regions(sim, key)
    sim._script_events = []
    sim.world.grid[:] = [0] * len(sim.world.grid)        # the live grid: only `live_walls` are walls
    for x, y in live_walls:
        sim.world.grid[(y + MAP_OFFSET) * sim.world.grid_width + x + MAP_OFFSET] = 1 << 10
    return sim


ROW = [(x, 2) for x in range(5)]
SWITCHED = [(x, 2) for x in range(5) if x != 2]      # the switch opened (2, 2): the ROM row is a full barrier


def test_travel_to_a_tile_a_script_opened_is_not_a_bad_target():
    sim = _live_map_sim((2, 3), ROW, SWITCHED)
    r = sim.travel_to([0, 6, 2, 2])
    assert r["reason"] != "bad_target", r.get("hint")
    assert (r["status"], r["reason"]) == ("done", "reached") and sim.walks[-1][:2] == (2, 2)


def test_travel_to_through_a_tile_a_script_opened_plans_and_walks_it():
    sim = _live_map_sim((2, 3), ROW, SWITCHED)
    r = sim.travel_to([0, 6, 2, 0])
    assert r["reason"] not in ("bad_target", "no_path", "not_on_graph"), r.get("hint")
    assert (r["status"], r["reason"]) == ("done", "reached") and sim.walks[-1][:2] == (2, 0)


def test_travel_to_from_the_opened_tile_itself_is_located_not_off_the_graph():
    sim = _live_map_sim((2, 2), ROW, SWITCHED)           # standing on the tile the ROM layout walls
    r = sim.travel_to([0, 6, 2, 0])
    assert r["reason"] not in ("bad_target", "no_path", "not_on_graph"), r.get("hint")
    assert (r["status"], r["reason"]) == ("done", "reached") and sim.walks[-1][:2] == (2, 0)


def test_travel_to_does_not_plan_through_a_tile_the_live_grid_closed_but_the_rom_left_open():
    sim = _live_map_sim((2, 3), [], ROW)
    r = sim.travel_to([0, 6, 2, 0])
    assert r["status"] == "failed" and sim.walks == [], r
    sim = _live_map_sim((2, 3), [], ROW)
    r = sim.travel_to([0, 6, 2, 2])                      # the closed tile itself is no target either
    assert (r["status"], r["reason"]) == ("failed", "bad_target") and sim.walks == [], r


def test_travel_to_follows_the_stored_edge_between_two_regions_the_live_grid_joins_not_a_direct_walk():
    """The stored graph has its own way between the ROM's two regions (a gate, a door): the live grid being open there does
    not replace it with a direct walk_to (the `same` rule: a plan on the stored graph goes first)."""
    sim = _live_map_sim((2, 3), ROW, [])                 # the ROM row splits the room in two; the live row is open
    sim._travel_nav = Nav(Graph(nodes=GYM.nodes, edges=GYM.edges + [edge("0.6:1", "0.6:0", "gate", None, at=(4, 4))]),
                          map_names=NAMES, areas=AREAS)
    r = sim.travel_to([0, 6, 2, 0])
    assert (r["status"], r["reason"]) == ("done", "reached"), r
    assert sim.walks[0][:2] == (4, 4) and r["legs"][0]["kind"] == "gate", (sim.walks, r["legs"])


@pytest.mark.parametrize("follower", [True, False])
def test_the_follower_on_a_cleared_obstacles_tile_is_not_the_obstacle(follower):
    """With the obstacle's cell on the edge and without it (an old graph); a real tree still is one."""
    sim = Sim(pos=(5, 5), objects=[Obj(5, 5, 6, 3, 0, follower)])
    named = {**edge("0.0:0", "0.0:2", "gate", "cut", at=(5, 5)), "obstacle": [5, 6]}
    assert sim._obstacle_dir(nav(), named, sim._state(), sim.world, (5, 5)) == ("present-gone" if follower else "down")
    sim.s.objects = [Obj(5, 6, 5, 3, 0, follower)]            # the world's cut tree is at (6,5)
    old = edge("0.0:0", "0.0:2", "gate", "cut", at=(5, 5))
    assert sim._obstacle_dir(nav(), old, sim._state(), sim.world, (5, 5)) == ("present-gone" if follower else "right")


@pytest.mark.parametrize("follower", [True, False])
def test_a_field_move_with_no_prompt_ran_when_only_the_follower_stands_ahead(follower):
    sim = Sim(pos=(5, 5), objects=[Obj(5, 6, 5, 3, 0, follower)])
    sim.client = NS(advance=lambda n: None)
    sim.dialog = ("CHIKO used Cut!", False)
    r = sim._field_move("Cut", "right")
    assert (r["status"], r["reason"]) == (("done", "field_move") if follower else ("failed", "field_move_refused"))
