"""D-238..D-240: a warp event is a door only if a step takes it, trainer-placed doors, and travel hints that name
trainers, items, the gate tile and the follower."""
import json
from types import SimpleNamespace as NS

from pipeline.exec.executor import Executor, _object_on
from pipeline.exec.travel import GateView, Nav, TravelMixin
from pipeline.paths import rom_dir
from pipeline.state.reader import GameState, Obj
from pipeline.world.graph import Graph, _keep_cond, _retile_trainer
from tests.test_dialogue import Sim, exw
from tests.test_executor import H, make, make_world
from tests.test_executor import Sim as WalkSim
from tests.test_travel import edge, node

SEAGLASS = "seaglass-3.0-b9f4d332"
EXTRACTED = rom_dir(SEAGLASS) / "extracted"
T72, T269 = {"trainer": 72, "beaten": True}, {"trainer": 269, "beaten": True}


# -- D-238: interact and warp events on plain tiles
def test_interact_facing_a_warp_event_on_a_plain_tile_presses_a():
    sim = Sim([])
    sim.read = lambda c, p: GameState(
        frame=0, mode="dialogue" if 1 <= sim.presses.count("A") < 2 else "overworld",
        map_group=0, map_num=0, x=0, y=0, facing="down", text="Do you want to go through?")
    r = exw(sim, warps=[(0, -1)]).interact("up")         # behaviour 0 (MB_NORMAL): no step fires it
    assert r.get("reason") != "door_ahead" and sim.presses[:2] == ["Up", "A"], r


def test_interact_facing_a_real_door_warp_still_refuses():
    sim = Sim([])
    sim.read = lambda c, p: GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=0, y=0, facing="down")
    r = exw(sim, warps=[(0, -1)], doors=[(0, -1)]).interact("up")
    assert (r["status"], r["reason"]) == ("failed", "door_ahead") and sim.presses == []


# -- D-239: trainer-placed doors
def _cmd(name, *args, addr=0):
    return NS(name=name, args=list(args), addr=addr)


def test_trainerbattle_before_a_door_setmetatile_needs_that_trainer():
    trail = [_cmd("trainerbattle", 0, 72, 1), _cmd("setmetatile", 1, 20, 0x201)]
    assert _retile_trainer(None, trail, 1, None) == [T72]
    assert _retile_trainer(None, [_cmd("lock"), _cmd("setmetatile", 1, 20, 0x201)], 1, None) is None


def test_a_checktrainerflag_branch_before_a_door_needs_that_trainer():
    # checktrainerflag 72; goto_if TRUE (cond 1) to 0x200: taken -> beaten, fallthrough -> unbeaten
    taken = [_cmd("checktrainerflag", 72), _cmd("goto_if", 1, 0x200), _cmd("setmetatile", 1, 20, 0x201, addr=0x200)]
    assert _retile_trainer(None, taken, 2, None) == [T72]
    fell = [_cmd("checktrainerflag", 72), _cmd("goto_if", 1, 0x200), _cmd("setmetatile", 1, 20, 0x201, addr=0x104)]
    assert _retile_trainer(None, fell, 2, None) == [{"trainer": 72, "beaten": False}]


def test_two_trainer_doors_join_as_any():
    joined = _keep_cond([T72], [T269])
    assert joined == [{"any": [[T72], [T269]]}]
    assert _keep_cond(joined, [T72]) == joined                      # no duplicate alternative
    assert _keep_cond([T72], [T72]) == [T72]
    assert _keep_cond([T72], None) is None                          # an unconditional placing still wins


def _two_warps():
    return Nav(Graph(nodes=[node("0.0", 0), node("0.1", 0)],
                     edges=[edge("0.0:0", "0.1:0", "warp", at=(3, 3)), edge("0.0:0", "0.1:0", "warp", at=(5, 5))]))


def _plan_ats(plan):
    return json.dumps(plan)


def test_planning_skips_a_current_map_warp_that_does_not_fire_live():
    shut = edge("0.0:0", "0.1:0", "warp", at=(3, 3))
    gv = GateView(live_warps=("0.0", {(5, 5)}))
    ok, why = gv.check(shut)
    assert not ok and "(3, 3)" in why and "takes no step on the live grid" in why
    assert gv.check(edge("0.0:0", "0.1:0", "warp", at=(5, 5)))[0]
    assert GateView(live_warps=("0.9", set())).check(shut)[0]        # another map's warps are not judged live
    plan = _two_warps().plan("0.0:0", {"0.1:0"}, gv)
    assert "no_path" not in plan and "[5, 5]" in _plan_ats(plan) and "[3, 3]" not in _plan_ats(plan), plan
    r = _two_warps().plan("0.0:0", {"0.1:0"}, GateView(live_warps=("0.0", set())))
    assert r["no_path"] and "takes no step on the live grid" in r["reason"]


def test_gateview_opens_the_any_gate_when_either_trainer_is_beaten():
    e = {**edge("8.1:1", "8.1:3", "warp", at=(1, 20)), "map": "8.1", "layout_flags": [{"any": [[T269], [T72]]}]}
    for beaten in ({72}, {269}, {72, 269}):
        assert GateView(trainer_beaten=lambda t, b=beaten: t in b).check(e) == (True, None), beaten
    ok, why = GateView(trainer_beaten=lambda t: False).check(e)
    assert not ok and "only after a script places it" in why
    assert "once trainer 269 is beaten or once trainer 72 is beaten" in why
    ok, why = GateView(trainer_beaten=lambda t: None).check(e)      # unreadable: not open, and said so
    assert not ok and "can not be read" in why
    assert GateView(trainer_beaten=lambda t: {72: False}.get(t))._need(e["layout_flags"][0]) is None


def test_extracted_petalburg_gym_door_needs_parker_or_norman():
    g = json.loads((EXTRACTED / "world_graph.json").read_text())
    (e,) = [e for e in g["edges"] if e["kind"] == "warp" and e["map"] == "8.1" and e["at"] == [1, 20]]
    (need,) = e["layout_flags"]
    assert sorted(alt[0]["trainer"] for alt in need["any"]) == [72, 269]
    assert all(len(alt) == 1 and alt[0]["beaten"] for alt in need["any"])


# -- D-240: hints
def test_need_text_names_the_trainer_class_name_and_tile():
    stub = NS(profile=NS(rom_id=SEAGLASS), rom=None)
    stub._trainer_info = lambda tid: Executor._trainer_info(stub, tid)
    stub._trainer_id = lambda script: {0xAAA: 72}.get(script)
    stub._source_for = lambda key: NS(md=NS(objects=[NS(x=9, y=9, script=0xBBB), NS(x=1, y=17, script=0xAAA)]))
    who = TravelMixin._trainer_where(stub, 72)
    assert who == "Cooltrainer Parker (trainer 72) at (1,17) of map 8.1"
    gv = GateView(trainer_name=lambda t: TravelMixin._trainer_where(stub, t))
    assert gv.need_text(T72) == f"once {who} is beaten"
    assert gv.need_text({"trainer": 72, "beaten": False}) == f"while {who} is unbeaten"
    assert TravelMixin._trainer_where(stub, 269) == "Leader Norman (trainer 269)"      # no object found: no tile


def test_fortree_devon_scope_gate_names_the_item_and_the_gate_tile():
    setters = json.loads((EXTRACTED / "flag_setters.json").read_text())
    items = json.loads((EXTRACTED / "items.json").read_text())
    names = {it["id"]: it["name"] for it in items.values()}
    g = json.loads((EXTRACTED / "world_graph.json").read_text())
    e = next(e for e in g["edges"] if e.get("gate") == "flag_clear:969" and e["at"] == [25, 7])
    ok, why = GateView(setters=setters, item_names=names, flag=lambda n: False).check(e)
    assert not ok
    assert "Devon Scope in the bag" in why and "item 735" not in why, why
    assert "from the gate tile (25,7), facing down" in why, why


def test_object_on_prefers_a_non_follower():
    fol, npc = Obj(1, 2, 0, 0, 1, True), Obj(5, 2, 0, 0, 1, False)
    assert _object_on([fol, npc], (2, 0)) is npc
    assert _object_on([fol], [2, 0]) is fol
    assert _object_on([fol, npc], (3, 0)) is None


def test_a_walk_blocked_by_the_follower_names_it():
    cells = {(2, y): (1, 0) for y in range(1, H)}
    sim = WalkSim(make_world(cells=cells), facing="right", walls=set(cells) | {(2, 0)})
    sim.s.objects = [Obj(24, 2, 0, 0, 1, True)]
    r = make(sim).walk_to(4, 0)
    assert r["reason"] == "blocked", r
    assert r["blocked_by"] == [{"local_id": 24, "at": [2, 0], "follower": True}]
    assert "your following Pokémon was" in r["hint"] and "(2,0)" in r["hint"], r["hint"]
