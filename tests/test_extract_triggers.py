"""triggers: what each step trigger's script does on each branch (push back, change tiles, run a special, scene)."""
import struct
from collections import Counter

from pipeline.rom.extract.triggers import coord_triggers, step_triggers, trigger_gates
from tests.test_extract_scan import MS, ROM_FILE, SEAGLASS, B, a, ctx_for, mi, needs_rom, obj

VAR_RESULT = 0x800D
OWN = 0x4003            # the triggers' own var (fires while it is 0)


def coord(x, y, script, var=OWN, value=0, elevation=3):
    return struct.pack("<hhBBHHHI", x, y, elevation, 0, var, value, 0, a(script) if script else 0)


def checkitem(i):        # checkitem i, 1; compare_var_to_value VAR_RESULT, 0
    return b"\x47" + struct.pack("<HH", i, 1) + b"\x21" + struct.pack("<HH", VAR_RESULT, 0)


def goto_if(cond, off):
    return b"\x06" + bytes([cond]) + struct.pack("<I", a(off))


def call_if(cond, off):
    return b"\x07" + bytes([cond]) + struct.pack("<I", a(off))


def compare(var, value):
    return b"\x21" + struct.pack("<HH", var, value)


def setvar(var, value):
    return b"\x16" + struct.pack("<HH", var, value)


def checkflag(f):
    return b"\x2b" + struct.pack("<H", f)


def setflag(f):
    return b"\x29" + struct.pack("<H", f)


def clearflag(f):
    return b"\x2a" + struct.pack("<H", f)


def push_player():       # applymovement 0xFF, <movement>; waitmovement 0
    return b"\x4f" + struct.pack("<HI", 0xFF, a(0x7F00)) + b"\x51\x00\x00"


def special(n):
    return b"\x25" + struct.pack("<H", n)


SETMETATILE = b"\xa2" + struct.pack("<HHHH", 1, 2, 0x200, 1)
WEATHER = b"\xa4\x08\x00\xa5"           # setweather 8; doweather
END = b"\x02"
GOGGLES, SAND, HELD = 266, 0x3100, 0x3140
SCENE, TILES, SWITCH, WEATHER_S, BAD, GUARD, VARCHECK, CONST = (0x3200, 0x3300, 0x3400, 0x3500, 0x3600, 0x3700,
                                                               0x3800, 0x3900)


def build():
    b = B()
    # Go-Goggles shape: without the item (VAR_RESULT == 0) pushed back; with it, its own var is set
    b.put(SAND, checkitem(GOGGLES) + goto_if(1, SAND + 0x30) + setvar(OWN, 1) + END)
    b.put(SAND + 0x30, push_player() + END)
    b.put(SCENE, push_player() + setflag(819) + setvar(0x40BF, 1) + END)    # a scene that also moves the player
    b.put(TILES, SETMETATILE + END)
    b.put(SWITCH, checkflag(0x63) + goto_if(1, SWITCH + 0x20) + special(0x8E) + setflag(0x63) + END)
    b.put(SWITCH + 0x20, special(0x8E) + clearflag(0x63) + END)
    b.put(WEATHER_S, WEATHER + END)
    b.put(BAD, b"\xe5" + END)                                                 # an opcode the table does not know
    b.put(GUARD, checkflag(50) + goto_if(1, GUARD + 0x20) + push_player() + END)
    b.put(GUARD + 0x20, END)
    b.put(VARCHECK, compare(0x4050, 3) + goto_if(4, VARCHECK + 0x20) + push_player() + END)   # var >= 3: let through
    b.put(VARCHECK + 0x20, END)
    # a value the script sets itself decides the branch: the setmetatile under 0x8004 == 2 never runs
    b.put(CONST, setvar(0x8004, 1) + compare(0x8004, 2) + call_if(1, CONST + 0x30) + END)
    b.put(CONST + 0x30, SETMETATILE + b"\x03")
    b.events(coords=[coord(12, 63, SAND), coord(14, 18, SCENE, var=0x40BF, elevation=4), coord(4, 12, TILES),
                     coord(4, 13, SWITCH), coord(17, 38, WEATHER_S, var=0), coord(1, 1, BAD), coord(2, 2, GUARD),
                     coord(3, 3, VARCHECK), coord(5, 5, CONST), coord(6, 6, 0, var=8)])
    return b


def run():
    ctx = ctx_for(build(), [mi(group=0, num=26, events=0x1000)])
    data, bad = coord_triggers(ctx.rom, ctx.profile, ctx.data["maps"])
    return {tuple(r["at"]): r for r in data["0.26"]}, bad


def test_an_item_check_push_back_is_pushed_back_unless_the_item_is_held():
    r = run()[0][(12, 63)]
    assert (r["kind"], r["kinds"], r["item"], r["elevation"], r["var"], r["value"]) == (
        "push_back", ["push_back", "scene"], GOGGLES, 3, OWN, 0)
    push, held = sorted(r["branches"], key=lambda b: b["when"][0]["held"])
    assert push["when"] == [{"item": GOGGLES, "held": False}] and push["classes"] == ["push_back"]
    assert (push["moves_player"], push["disables"]) == (True, False)
    assert held["when"] == [{"item": GOGGLES, "held": True}] and held["classes"] == ["scene"]
    assert held["sets"]["vars"] == [[OWN, 1]] and held["disables"]


def test_a_scene_that_moves_the_player_but_sets_its_own_var_is_a_scene():
    r = run()[0][(14, 18)]
    assert (r["kind"], r["item"], r["sets"]) == ("scene", None, {"flags": [819], "vars": [[0x40BF, 1]]})


def test_setmetatile_changes_the_room():
    assert run()[0][(4, 12)]["kind"] == "map_change"


def test_a_switch_through_a_special_is_an_unknown_effect_kept_by_number_per_branch():
    r = run()[0][(4, 13)]
    assert (r["kind"], r["kinds"], r["item"]) == ("unknown_effect", ["unknown_effect", "scene"], None)
    by = {b["when"][0]["set"]: b for b in r["branches"]}
    assert by[False]["specials"] == [0x8E] and by[False]["sets"]["flags"] == [0x63]
    assert by[True]["clears"]["flags"] == [0x63] and by[True]["classes"] == ["unknown_effect"]


def test_weather_is_ambient_and_a_script_less_event_is_a_weather_change():
    t = run()[0]
    assert t[(17, 38)]["kind"] == "ambient"
    assert (t[(6, 6)]["kind"], t[(6, 6)]["script"], t[(6, 6)]["branches"][0]["weather"]) == ("ambient", "0x00000000", 8)


def test_an_unknown_opcode_is_unknown_never_guessed():
    t, bad = run()
    assert t[(1, 1)]["kind"] == "unknown"
    assert t[(1, 1)]["branches"][0]["unknown"].startswith("unknown opcode 0xE5")
    assert bad == {"unknown opcode 0xE5": 1}


def test_the_push_back_condition_reads_which_way_each_check_goes():
    t = run()[0]
    (g,) = [b for b in t[(2, 2)]["branches"] if "push_back" in b["classes"]]
    assert g["when"] == [{"flag": 50, "set": False}] and t[(2, 2)]["item"] is None
    (v,) = [b for b in t[(3, 3)]["branches"] if "push_back" in b["classes"]]
    assert v["when"] == [{"var": 0x4050, "op": "<", "value": 3}]


def test_a_value_the_script_sets_itself_is_followed_not_listed():
    r = run()[0][(5, 5)]
    assert r["kind"] == "ambient" and [b["when"] for b in r["branches"]] == [[]]


def test_only_item_push_backs_are_graph_gates():
    ctx = ctx_for(build(), [mi(group=0, num=26, events=0x1000)])
    assert trigger_gates(coord_triggers(ctx.rom, ctx.profile, ctx.data["maps"])[0]) == {"0.26": [[12, 63, 3, GOGGLES]]}


def test_the_step_writes_triggers_json(monkeypatch):
    written = {}
    monkeypatch.setattr("pipeline.rom.extract.triggers.write_json", lambda rid, name, data: written.setdefault(name, data))
    ctx = ctx_for(build(), [mi(group=0, num=26, events=0x1000)])
    step_triggers(ctx)
    assert len(written["triggers"]["0.26"]) == 10
    assert any(k == "step trigger" for k, _a, _d in ctx.report.undecoded_items)


# -- review fixes: battles, turns in place, warps, object moves, switch ends, contradictions --------------------------

def move_player(movement):        # applymovement 0xFF, <movement>
    return b"\x4f" + struct.pack("<HI", 0xFF, a(movement))


def build_more():
    b = B()
    b.put(0x7E00, b"\x01\x1d\xfe")                     # FACE_UP, WALK_IN_PLACE_NORMAL_DOWN: turns in place
    b.put(0x7E10, b"\x01\x08\xfe")                     # FACE_UP, WALK_NORMAL_DOWN: a step
    b.put(0x4000, b"\x5c\x00\x05\x00\x00\x00" + struct.pack("<II", a(0x7000), a(0x7000)) + setvar(OWN, 1) + END)
    b.put(0x4100, move_player(0x7E00) + END)
    b.put(0x4200, move_player(0x7E10) + END)
    b.put(0x4300, b"\x39\x01\x02\x03" + struct.pack("<HH", 4, 5) + END)              # warp 1.2 warp 3 (4, 5)
    b.put(0x4400, b"\x53\x03\x00" + END)                                          # removeobject 3
    # a push, then a called switch: case 1 and 2 return; no case matched ends the script there
    b.put(0x4500, move_player(0x7E10) + b"\x04" + struct.pack("<I", a(0x4540)) + setvar(OWN, 1) + END)
    b.put(0x4540, compare(0x8004, 1) + goto_if(1, 0x4580) + compare(0x8004, 2) + goto_if(1, 0x4580) + END)
    b.put(0x4580, b"\x03")
    # var != 1, then var == 1: the second side can not happen
    b.put(0x4600, compare(0x4050, 1) + goto_if(5, 0x4640) + END)
    b.put(0x4640, compare(0x4050, 1) + goto_if(1, 0x4680) + END)
    b.put(0x4680, SETMETATILE + END)
    # a push, then a switch in the main script: no case matched releases the player and ends
    b.put(0x4700, move_player(0x7E10) + compare(0x4001, 1) + goto_if(1, 0x4740) + compare(0x4001, 2)
          + goto_if(1, 0x4740) + b"\x6b" + END)
    b.put(0x4740, setvar(OWN, 1) + END)
    b.put(0x4800, b"\xd3\x01\x00" + END)                                       # moverotatingtileobjects 1 (a puzzle)
    # a push, then a single `if`: its fall-through end is a real branch, not a switch with no case matched
    b.put(0x4900, move_player(0x7E10) + compare(0x4001, 1) + goto_if(1, 0x4740) + b"\x6b" + END)
    # setwildbattle 382, 70 (no item, no second Pokemon); special 0x123 starts it
    b.put(0x4A00, b"\xb6" + struct.pack("<HBHHBH", 382, 70, 0, 0, 0, 0) + special(0x123) + END)
    # a rival shape: the player's gender picks one of two no-intro trainer battles
    b.put(0x4B00, b"\xa0" + compare(VAR_RESULT, 0) + goto_if(1, 0x4B40) + b"\x5c\x03" + struct.pack("<HHI", 9, 0, a(0x7000))
          + setvar(OWN, 1) + END)
    b.put(0x4B40, b"\x5c\x03" + struct.pack("<HHI", 8, 0, a(0x7000)) + setvar(OWN, 1) + END)
    b.events(coords=[coord(7, 7, 0x4000), coord(8, 8, 0x4100), coord(8, 9, 0x4200), coord(9, 9, 0x4300),
                     coord(9, 10, 0x4400), coord(10, 10, 0x4500), coord(11, 11, 0x4600), coord(12, 12, 0x4700),
                     coord(13, 13, 0x4800), coord(14, 14, 0x4900), coord(15, 15, 0x4A00), coord(16, 16, 0x4B00)])
    ctx = ctx_for(b, [mi(group=0, num=1, events=0x1000)])
    return {tuple(r["at"]): r for r in coord_triggers(ctx.rom, ctx.profile, ctx.data["maps"])[0]["0.1"]}


def test_a_script_goes_on_after_a_battle_without_a_script_pointer():
    r = build_more()[(7, 7)]
    assert r["kind"] == "scene" and r["sets"]["vars"] == [[OWN, 1]]


def test_a_trigger_that_starts_a_battle_names_its_trainers_per_branch_and_its_wild_species():
    t = build_more()
    assert t[(7, 7)]["battle"] == {"trainers": [[5]]} and t[(7, 7)]["branches"][0]["trainers"] == [5]
    assert t[(16, 16)]["kind"] == "scene" and t[(16, 16)]["battle"] == {"trainers": [[8], [9]]}
    assert t[(15, 15)]["battle"] == {"wild": [382]}
    assert "battle" not in t[(8, 9)] and "trainers" not in t[(8, 9)]["branches"][0]


def test_a_turn_in_place_is_not_a_push_and_a_step_is():
    t = build_more()
    assert t[(8, 8)]["kind"] == "ambient" and not t[(8, 8)]["branches"][0]["moves_player"]
    assert t[(8, 9)]["kind"] == "push_back"


def test_a_warp_or_an_object_moved_by_a_live_trigger_is_an_unknown_effect():
    t = build_more()
    assert t[(9, 9)]["kind"] == "unknown_effect" and t[(9, 9)]["branches"][0]["warps"] == [[1, 2, 3, 4, 5]]
    assert t[(9, 10)]["kind"] == "unknown_effect" and t[(9, 10)]["branches"][0]["moves_objects"] == [3]


def test_a_switch_end_no_case_reaches_is_kept_but_does_not_decide_the_kind():
    r = build_more()[(10, 10)]
    assert r["kind"] == "scene" and "push_back" not in r["kinds"]
    (unsure,) = [b for b in r["branches"] if b.get("unsure")]
    assert unsure["classes"] == ["push_back"] and unsure["unknown"] is None


def test_a_main_script_switch_end_past_a_release_does_not_decide_the_kind():
    """Review of 109c74a: one-time rival scenes stayed unknown_effect through an `end` after `releaseall`."""
    r = build_more()[(12, 12)]
    assert r["kind"] == "scene" and "push_back" not in r["kinds"]
    assert [b["classes"] for b in r["branches"] if b.get("unsure")] == [["push_back"]]


def test_a_single_if_whose_fall_through_ends_is_a_real_branch():
    """Review of 2f8247a: one `if ... goto; end` was read as a switch where no case matched."""
    r = build_more()[(14, 14)]
    assert r["kind"] == "push_back" and not [b for b in r["branches"] if b.get("unsure")]


def test_a_rotating_tile_puzzle_number_is_no_object():
    r = build_more()[(13, 13)]
    assert r["kind"] == "unknown_effect" and r["branches"][0]["moves_objects"] == [None]


def test_a_side_that_contradicts_what_the_path_knows_is_dropped():
    r = build_more()[(11, 11)]
    assert r["kind"] == "ambient" and all(b["setmetatile"] == 0 for b in r["branches"])


@needs_rom
def test_the_survey_cases_on_seaglass():
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.world.rom_image import RomImage

    profile, rom = load_profile(SEAGLASS), RomImage(ROM_FILE)
    d, _ = coord_triggers(rom, profile, list_maps(rom, profile))
    t = {(mk, tuple(r["at"])): r for mk, rs in d.items() for r in rs}
    for xy in [(11, 63), (12, 63), (13, 63), (14, 63), (12, 44), (13, 43), (14, 42), (16, 40), (17, 39), (18, 38)]:
        r = t[("0.26", xy)]
        assert (r["kind"], r["item"], r["var"], r["value"], r["elevation"]) == ("push_back", 734, 0x4003, 0, 3)
    gym = t[("10.0", (4, 12))]
    assert gym["kind"] == "unknown_effect" and gym["item"] is None and 99 in gym["sets"]["flags"]
    assert any(set(b["specials"]) == {0x8E, 0x8F, 0x91} for b in gym["branches"])
    mf = t[("24.0", (14, 18))]
    assert (mf["kind"], mf["var"], 819 in mf["sets"]["flags"]) == ("scene", 0x40BF, True)
    assert ("0.26", (17, 37)) not in t and t[("0.26", (17, 38))]["kind"] == "ambient"
    assert Counter(r["kind"] for rs in d.values() for r in rs) == {"ambient": 121, "scene": 118, "unknown_effect": 76,
                                                      "push_back": 34, "map_change": 24}


def test_a_battle_trigger_records_the_flag_its_map_script_arms_it_under():
    """Review finding 8: Marine Cave's map script sets the Kyogre trigger's var only while a flag is clear, and the
    battle sets that flag: the record keeps the check, so the stop can end once the flag reads set."""
    b = B()
    b.put(0x4A00, b"\xb6" + struct.pack("<HBHHBH", 382, 70, 0, 0, 0, 0) + special(0x123) + END)
    b.put(0x4C00, checkflag(446) + goto_if(1, 0x4C40) + setvar(OWN, 1) + END)
    b.put(0x4C40, END)
    b.put(MS, b"\x03" + struct.pack("<I", a(0x4C00)) + b"\x00")
    b.events(coords=[coord(9, 26, 0x4A00, value=1), coord(9, 27, 0x4A00, value=2)])
    ctx = ctx_for(b, [mi(group=0, num=1, events=0x1000, scripts=MS)])
    t = {tuple(r["at"]): r for r in coord_triggers(ctx.rom, ctx.profile, ctx.data["maps"])[0]["0.1"]}
    assert t[(9, 26)]["armed_while"] == [{"flag": 446, "set": False}]
    assert "armed_while" not in t[(9, 27)]            # nothing arms value 2


def test_a_saved_variable_another_script_may_set_keeps_the_trigger_unread():
    """Re-review B2: a saved (not temporary) variable armed by some other script too may be armed while the flag
    reads spent; the engine clears only TEMP_VARS on map load. Then no armed_while: the stop stays."""
    saved = 0x4050
    b = B()
    b.put(0x4A00, b"\xb6" + struct.pack("<HBHHBH", 382, 70, 0, 0, 0, 0) + special(0x123) + END)
    b.put(0x4C00, checkflag(446) + goto_if(1, 0x4C40) + setvar(saved, 1) + END)
    b.put(0x4C40, END)
    b.put(0x4D00, setvar(saved, 1) + END)                                     # an NPC that arms it too
    b.put(MS, b"\x03" + struct.pack("<I", a(0x4C00)) + b"\x00")
    b.events(coords=[coord(9, 26, 0x4A00, var=saved, value=1)], objs=[obj(1, 2, 3, 0x4D00)])
    ctx = ctx_for(b, [mi(group=0, num=1, events=0x1000, scripts=MS)])
    (r,) = coord_triggers(ctx.rom, ctx.profile, ctx.data["maps"])[0]["0.1"]
    assert "armed_while" not in r
