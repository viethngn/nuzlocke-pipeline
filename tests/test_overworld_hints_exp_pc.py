"""D-241..D-244: grind's gate-on-the-way hint, area_info gates, get_state water, the in-battle learn prompt for walking
tools, the exp-cap note wording and if_sent_in, Seaglass cap 33 halving and the PC that heals on withdrawal."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from pipeline import mcp_server
from pipeline.exec.grind import exp_estimate
from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import Rules
from pipeline.state.reader import GameState
from pipeline.world import behaviors as B
from tests.test_field import GRASS, H, PLACES, W, Sim, make_world
from tests.test_lookups_bag_team_pc import Tables, mon as box_mon, storage
from tests.test_nuzlocke_engine import _seaglass_catch, env  # noqa: F401 - env is a fixture

ROM = Path(__file__).resolve().parent.parent / "roms" / "seaglass-3.0-b9f4d332"
EXT = ROM / "extracted"
needs_ext = pytest.mark.skipif(not (EXT / "areas.json").exists(), reason="extracted json not present")


# -- D-241: no reachable encounter tile names the closed gates on the way (fewest wins)
def _regions_sim(edges, labels):
    """GRASS world: grass is region 1, the player's (0, 0) region 0; `labels` puts extra regions on spare tiles."""
    sim = Sim(make_world(GRASS))
    label = {(x, y): 1 if (x, y) in GRASS else 0 for y in range(H) for x in range(W)}
    label.update(labels)
    sim._regions = lambda key: (label, lambda i: f"{key}:{i}")
    out = {}
    for e in edges:
        out.setdefault(e["from"], []).append(e)
    sim._nav = lambda: NS(places=PLACES, out=out)
    return sim


def gate(a, b, g, at):
    return {"from": f"0.0:{a}", "to": f"0.0:{b}", "kind": "gate", "gate": g, "at": list(at), "map": "0.0"}


def test_no_reachable_hint_names_the_way_with_fewer_closed_gates():
    # Route 111 shape: the desert's rock is not next to the grass region (a free step follows it); a two-gate way
    # (cut, then strength) is listed first
    sim = _regions_sim([gate(0, 3, "cut", (1, 4)), gate(3, 1, "strength", (2, 4)),
                        gate(0, 2, "rock_smash", (18, 102)), gate(2, 1, "", (7, 1))],
                       {(7, 0): 2, (7, 1): 3})
    r = sim.find_encounter("land")
    assert (r["status"], r["reason"]) == ("failed", "no_reachable_encounter_tiles") and sim.walks == []
    assert "the way is closed by rock_smash at (18, 102): travel_to a tile past it first" in r["hint"]
    assert "cut" not in r["hint"] and "strength" not in r["hint"]


def test_no_reachable_hint_chains_every_closed_gate_in_order():
    sim = _regions_sim([gate(0, 2, "cut", (1, 4)), gate(2, 1, "rock_smash", (18, 102))], {(7, 0): 2})
    assert "closed by cut at (1, 4), then rock_smash at (18, 102):" in sim.find_encounter("land")["hint"]


# -- D-241: area_info gates
@needs_ext
@pytest.mark.parametrize("flags, flag, listed", [(bytes(400), lambda n: False, True),
                                                 (bytes(400), lambda n: n == 969, False),
                                                 (bytes(100), lambda n: False, False)])     # flag 969 unread
def test_area_info_lists_fortree_devon_scope_gate_only_while_it_reads_clear(flags, flag, listed):
    ex = L.Extracted(EXT)
    st = NS(map_group=0, map_num=4, flags=flags, flag=flag, badges=0, var=lambda n: None)
    gates = L.area_info(ex, state=st, area="Fortree City").get("gates") or []
    hit = [g for g in gates if g.startswith("flag_clear:969")]
    assert bool(hit) is listed
    if listed:
        assert "Devon Scope" in hit[0]
    assert "gates" not in L.area_info(ex, area="Fortree City")                               # no live state


# -- D-241: get_state detail lists water tiles nearest first
def test_get_state_detail_gives_water_tiles_nearest_first(monkeypatch):
    world = make_world({(5, 1): 0x21, (2, 4): 0x21, (6, 5): 0x21, (1, 1): 0x20})
    world.tile_attrs = {"encounter": {0x20, 0x21}, "surfable": {0x21}}      # 0x20 sand (land), 0x21 water
    st = GameState(frame=1, mode="overworld", map_group=0, map_num=1, x=2, y=2)
    ex = NS(world_cache=NS(get=lambda *a: world), rom=None, room_objects=lambda s: [])
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "exits", lambda w: [])
    out = mcp_server.get_state(True)
    assert out["water"] == [[2, 4], [5, 1], [6, 5]] and out["tall_grass"] == [[1, 1]]


# -- D-242: in battle the learn question is read from the battle screen
class _Battle:
    _pending_learn, _evo = {"mon": "Zubby", "move": "Bite"}, None


def _grind_in_battle(screen):
    sim = Sim(make_world(GRASS))
    sim.s.mode, sim.s.text = "battle", ""          # GameState.text is read only in dialogue
    sim._battle = _Battle()
    with mock.patch("pipeline.battle.screen.read_screen", screen):
        return sim.find_encounter("land"), sim


@pytest.mark.parametrize("scr", [NS(phase="prompt", all_text="Delete a move to make room for Bite?", script_kind=None),
                                 NS(phase="prompt", all_text="", script_kind="learn_move"),
                                 NS(phase="prompt", all_text="", script_kind="stop_learning")])
def test_grind_path_in_battle_with_the_learn_question_is_choice_prompt(scr):
    r, sim = _grind_in_battle(lambda *a: scr)
    assert (r["status"], r["reason"]) == ("interrupted", "choice_prompt") and sim.walks == []
    assert "learn_move(forget=slot or None)" in r["hint"] and "Zubby learning Bite" in r["hint"]


def _boom(*a):
    raise RuntimeError("no battle screen")


@pytest.mark.parametrize("screen", [lambda *a: NS(phase="prompt", all_text="What will Zubby do?", script_kind=None),
                                    lambda *a: NS(phase="action", all_text="What will Zubby do?", script_kind=None),
                                    _boom])
def test_grind_path_in_battle_without_the_learn_question_is_battle(screen):
    r, sim = _grind_in_battle(screen)
    assert (r["status"], r["reason"]) == ("interrupted", "battle") and sim.walks == []
    assert r["hint"] == "a battle is open: battle_turn plays it on; nothing walked"


# -- D-243: exp-cap note wording and if_sent_in
def test_exp_note_says_exp_is_not_split_and_lists_others_if_sent_in(env):  # noqa: F811
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)            # share off: Capped (pers 1) in front, Low (2) not
    note = eng.exp_cap_note(b, battlers=[1])
    assert [r["name"] for r in note["members"]] == ["Capped"]
    assert [r["name"] for r in note["if_sent_in"]] == ["Low"] and "if_sent_in" not in note["if_sent_in"][0]
    assert "exp is not split" in note["note"] and "sending more in lowers no one's gain" in note["note"]
    assert "keeps its share" not in note["note"] and "`if_sent_in`" in note["note"]


@pytest.mark.parametrize("gen, unknown", [(3, False), (5, False), (None, True)])
def test_exp_note_before_gen_6_says_exp_is_split_and_has_no_if_sent_in(env, gen, unknown):  # noqa: F811
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    eng._profile["mechanics"]["gen"] = gen                 # gen 3-5 (B_SPLIT_EXP below Gen 6) or unknown
    note = eng.exp_cap_note(b, battlers=[1])
    assert "if_sent_in" not in note and "`if_sent_in`" not in note["note"]
    assert "exp is not split" not in note["note"] and "lowers no one's gain" not in note["note"]
    assert "keeps its share (exp is split between the Pokémon sent in" in note["note"]
    assert ("if this ROM splits it" in note["note"]) is unknown


def test_if_sent_in_never_triggers_the_note(env):  # noqa: F811
    eng, b = _seaglass_catch(env, 16 ** 3 - 10)
    assert eng.exp_cap_note(b, battlers=[2]) is None          # only Capped (not in front) could pass the cap


def test_exp_note_with_the_share_on_has_no_if_sent_in(env):  # noqa: F811
    eng, b = _seaglass_catch(env, 16 ** 3 - 10, share_on=True)
    note = eng.exp_cap_note(b, battlers=[1])
    assert "if_sent_in" not in note and "exp is not split" in note["note"]


# -- D-244: Seaglass cap 33 halving and the PC healing on withdrawal
def _seaglass_mechanics():
    return json.loads((ROM / "profile.json").read_text())["mechanics"]


def test_seaglass_halves_at_cap_33():
    ec = _seaglass_mechanics()["exp_cap"]
    assert ec["proven_caps"] == [15, 33]
    halved = exp_estimate(100, 30, 33, gen=9, cap=33, exp_cap=ec)
    whole = exp_estimate(100, 30, 33, gen=9, cap=33, exp_cap={**ec, "proven_caps": [15]})
    assert halved < whole and abs(whole - 2 * halved) <= 2


@needs_ext
def test_extracted_mechanics_reads_the_profile():
    assert L.Extracted(EXT).mechanics["pc_heals_on_withdraw"]["heals"] is True


def _pc(ex, mons, led=None):
    st = storage(ex)
    st["boxes"][0]["mons"] = mons
    return L.pc(ex, led or RunLedger(), None, Rules(), storage=st, tables=Tables())["boxes"][0]["mons"]


@needs_ext
def test_pc_shows_a_hurt_statused_mon_healed_with_stored_values():
    ex = L.Extracted(EXT)
    hurt, asleep, full = box_mon(ex, personality=7), box_mon(ex, personality=9, status=3), box_mon(ex, personality=10)
    asleep.hp = full.hp = 40
    v = _pc(ex, [{"slot": 0, "mon": hurt}, {"slot": 1, "mon": asleep}, {"slot": 2, "mon": full}])
    assert (v[0]["hp"], v[0]["status"], v[0]["stored_hp"], v[0]["stored_status"]) == (40, None, 30, None)
    assert (v[1]["hp"], v[1]["status"], v[1]["stored_hp"]) == (40, None, 40) and v[1]["stored_status"]
    assert v[2]["hp"] == 40 and "stored_hp" not in v[2]                  # nothing to heal: no stored values
    assert (hurt.hp, asleep.status) == (30, 3)                           # only the view heals: the rules read the box


@needs_ext
def test_pc_keeps_a_zero_hp_mon_as_stored_and_dead():
    ex = L.Extracted(EXT)
    dead = box_mon(ex, personality=7)
    dead.hp = 0
    led = RunLedger()
    led.dead[7] = "ev1"
    v = _pc(ex, [{"slot": 0, "mon": dead}], led)[0]
    assert v["hp"] == 0 and "stored_hp" not in v and v["standing"]["dead"] is True and dead.hp == 0


@needs_ext
def test_pc_without_the_profile_field_is_unchanged():
    ex = L.Extracted(EXT)
    ex._c["mechanics#"] = {}                                  # a ROM whose profile has no pc_heals_on_withdraw
    v = _pc(ex, [{"slot": 0, "mon": box_mon(ex, personality=9, status=3)}])[0]
    assert v["hp"] == 30 and v["status"] and "stored_hp" not in v and "stored_status" not in v
