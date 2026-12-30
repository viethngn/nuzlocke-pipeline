"""`nuz extract` part 3 on a pokeemerald-expansion 1.15.2 ROM (Heart & Soul v2.0.6): script commands (base + patch,
the fixed 41-byte trainerbattle, the +ROM_SIZE native tag), std scripts, battle strings read directly, battle prompt
opcodes, the move-target enum, starters, badge flags and the not-applicable checks (D-528). Expected values: the hns
source (.scratch/hns) and the inventory's ROM checks."""
import json
import shutil
import struct
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract.script import cmds_for, createmon_extra_len, decode_at, script_ptrs, tb_trainers, untag
from pipeline.world.rom_image import ROM_BASE, RomImage

HNS = "pokemon-hns-79ee6df0"
ROM_FILES = sorted((rom_dir(HNS) / "rom").glob("*.gba"))
needs_rom = pytest.mark.skipif(not ROM_FILES, reason="Heart & Soul ROM not present")
HNS_PROFILE = SimpleNamespace(rom_id=HNS, layout="expansion", mechanics={"engine": "pokeemerald-expansion 1.15.2"})


@pytest.fixture(scope="module")
def ext(tmp_path_factory):
    import pipeline.cli as cli
    import pipeline.rom.engine as eng
    import pipeline.rom.extract as ex
    import pipeline.rom.extract.output as out
    import pipeline.rom.profile as pm
    from pipeline.rom.profile import Profile

    tmp = tmp_path_factory.mktemp("hns")
    (tmp / "rom").mkdir()
    (tmp / "rom" / ROM_FILES[0].name).symlink_to(ROM_FILES[0].resolve())
    for f in ("engine_patch.json", "anchors.json"):
        shutil.copy(rom_dir(HNS) / f, tmp / f)
    mp = pytest.MonkeyPatch()
    for mod in (cli, eng, ex, out, pm):
        mp.setattr(mod, "rom_dir", lambda i: tmp)
    try:
        pm.save_profile(Profile(HNS, "", "pokeemerald", "expansion"))     # as `nuz onboard` leaves it
        assert cli.cmd_tables(type("A", (), {"rom_id": HNS, "json": False})()) == 0
        rc = ex.run_extract(HNS, None)
        read = lambda n: json.loads((tmp / "extracted" / f"{n}.json").read_text())   # noqa: E731
        yield SimpleNamespace(rc=rc, profile=pm.load_profile(HNS), events=read("script_events"),
                              battle_text=read("battle_text"), bosses=read("bosses"), fly=read("fly"), graph=read("world_graph"),
                              rom=RomImage(tmp / "rom" / ROM_FILES[0].name),
                              report=(tmp / "extracted" / "extraction_report.md").read_text())
    finally:
        mp.undo()


def _rom(code: bytes, at: int = 0x100) -> RomImage:
    data = bytearray(0x1000)
    data[at:at + len(code)] = code
    return RomImage.from_bytes(bytes(data))


# -- script commands (no ROM) -------------------------------------------------------------------------------------

def test_hns_command_table_is_the_base_plus_the_patch():
    c = cmds_for(HNS_PROFILE)
    assert c[0xE7]["name"] == "applymovement2" and c[0xF6]["name"] == "checkpartymove"      # hns script_cmd_table.inc
    assert c[0x7C] == {"name": "checkfieldmove", "args": ["byte", "byte"]} and 0x79 not in c
    assert cmds_for(SimpleNamespace(layout="expansion"))[0x7C]["name"] == "checkpartymove"   # 1.9.3 unchanged


def test_fixed_trainerbattle_is_41_bytes_with_the_trainer_at_3():
    # hns asm/macros/event.inc:812 trainerbattle: op, flags, localIdA, u16 trainerA, introA, defeatA, eventA, localIdB,
    # u16 trainerB, introB, defeatB, eventB, victory, cannotBattle, rivalBattleFlags
    code = struct.pack("<BBBHIIIBHIIIIIB", 0x5C, 0x24, 0, 402, ROM_BASE + 0x800, ROM_BASE + 0x840, ROM_BASE + 0x900,
                       0, 0, 0, 0, 0, 0, 0, 0) + b"\x02"
    cmd = decode_at(_rom(code), ROM_BASE + 0x100, cmds_for(HNS_PROFILE))
    assert (cmd.name, cmd.length) == ("trainerbattle", 41)
    assert tb_trainers(cmd) == [402] and script_ptrs(cmd) == [ROM_BASE + 0x900]
    two = struct.pack("<BBBHIIIBHIIIIIB", 0x5C, 0x01, 0, 10, 0, ROM_BASE + 0x840, 0, 0, 11, 0, ROM_BASE + 0x880, 0, 0, 0, 0)
    cmd = decode_at(_rom(two), ROM_BASE + 0x100, cmds_for(HNS_PROFILE))
    assert tb_trainers(cmd) == [10, 11] and script_ptrs(cmd) == []


def test_native_pointer_tag_is_stripped_on_1_15_2_only():
    code = b"\x23" + struct.pack("<I", 0x0A20B30D)       # callnative ScrCmd_createmon, requests_effects=1
    assert decode_at(_rom(code), ROM_BASE + 0x100, cmds_for(HNS_PROFILE)).args == [0x0820B30D]
    assert decode_at(_rom(code), ROM_BASE + 0x100, cmds_for(SimpleNamespace(layout="expansion"))).args == [0x0A20B30D]
    assert untag(0x0820B30D) == 0x0820B30D and untag(0x0A000001) == 0x08000001


def test_createmon_inline_data_counts_the_dmax_level_bit():
    flags = (1 << 2) | (1 << 4) | (1 << 24)              # nature, gender (always on 1.15.2), dmaxLevel
    rom = _rom(bytes([0, 6]) + struct.pack("<HHI", 1, 5, flags))
    assert createmon_extra_len(rom, ROM_BASE + 0x100) == 10 + 2 * 3


def test_ext_ctrl_codes_0x19_to_0x1c_take_their_arguments():
    from pipeline.rom.charmap import decode_text
    # hns src/string_util.c:709: SPEAKER 0 args, ACCENT 1, BACKGROUND 1, TEXT_COLORS 3 (A = 0xBB, B = 0xBC)
    assert decode_text(bytes([0xBB, 0xFC, 0x1C, 1, 2, 3, 0xFC, 0x1A, 9, 0xFC, 0x1B, 9, 0xFC, 0x19, 0xBC, 0xFF])) == "AB"


def test_direct_battle_string_finder_needs_the_exact_count():
    from pipeline.rom.extract.battle_text import find_battle_strings_direct
    data = bytearray(0x4000)
    data[0x2000:0x2004] = b"\xbb\xff\x00\x00"                     # "A"
    for k in range(20):
        struct.pack_into("<I", data, 0x1000 + 4 * k, ROM_BASE + 0x2000)
    struct.pack_into("<4H", data, 0x100, 0x4B01, 0x0092, 0x5898, 0x4770)   # ldr r3,=table; lsl r2,r2,#2; ldr r0,[r3,r2]
    struct.pack_into("<I", data, 0x108, ROM_BASE + 0x1000)
    rom = RomImage.from_bytes(bytes(data))
    assert find_battle_strings_direct(rom, 20)["addr"] == ROM_BASE + 0x1000
    assert find_battle_strings_direct(rom, 21) is None


# -- the H&S ROM --------------------------------------------------------------------------------------------------

@needs_rom
def test_std_scripts_found_with_the_1_15_2_shape(ext):
    std = ext.profile.rom_tables["std_scripts"]
    assert (std["addr"], std["count"]) == ("0x08294B00", 13)
    assert ext.profile.rom_tables["createmon_native"]["addr"] == "0x0820B30D"      # untagged


@needs_rom
def test_trainerbattle_on_the_rom(ext):
    cmd = decode_at(ext.rom, 0x082D240D, cmds_for(ext.profile))
    assert (cmd.length, cmd.args[0], tb_trainers(cmd)) == (41, 0x04, [402])
    assert {e["trainer"] for e in ext.events if e["type"] == "trainer_battle" and e["map"] == "3.5"} >= {402}


@needs_rom
def test_battle_strings_are_the_real_table_not_the_sound_effect_names(ext):
    from pipeline.rom.extract.battle_text import _slots, find_battle_strings
    assert ext.battle_text["table"] == {"addr": "0x08477838", "start": 0, "count": 698}
    # the 1.9.3 reader shape picks a 675-slot sound-effect name table (`sub #1`): never taken on 1.15.2
    assert find_battle_strings(ext.rom)["addr"] == 0x084EE334 and _slots(ext.rom, 0x084EE334) == 675
    s = ext.battle_text["strings"]
    assert s["STRINGID_TARGETFAINTED"] == s["STRINGID_ATTACKERFAINTED"] == "{B_SCR_ACTIVE_NAME_WITH_PREFIX} fainted!\\p"
    assert s["STRINGID_PLAYERWHITEOUT2"].startswith("You panicked and dropped")
    assert s["STRINGID_PLAYERPAIDPRIZEMONEY"].startswith("You gave")
    assert s["STRINGID_PLAYERLOSTTOENEMYTRAINER"] is None
    assert "- PASS every battle string our code reads has a template" in ext.report


@needs_rom
def test_battle_prompts_use_the_1_15_2_opcodes(ext):
    bp = ext.profile.mechanics["battle_prompts"]
    assert bp["opcodes"] == {"yesnobox": 0x66, "yesnoboxlearnmove": 0x59, "yesnoboxstoplearningmove": 0x5A,
                             "trygivecaughtmonnick": 0xD5}
    assert bp["text_opcodes"] == {"endselectionscript": 0x43}
    sym = ext.profile.symbols
    assert (sym["gBattlescriptCurrInstr"].addr, sym["gBattleCommunication"].addr,
            sym["gBattleScripting.learnMoveState"].addr) == (0x02000128, 0x020001BC, 0x02000107)


@needs_rom
def test_move_targets_read_as_the_enum(ext):
    mt = ext.profile.mechanics["move_targets"]
    assert mt["kind"] == "enum" and mt["checked"]["Haze"] == "TARGET_FIELD"
    assert "- PASS MOVE_TARGET enum names match the engine data (anchor moves)" in ext.report


@needs_rom
def test_starters_badges_and_rivals(ext):
    starters = [(e["map"], e["species"], e["level"]) for e in ext.events if e.get("starter")]
    assert starters == [("1.0", 152, 5), ("1.0", 155, 5), ("1.0", 158, 5)]   # sStarterMon order = VAR_STARTER_MON
    badges = {e["flag"] for e in ext.events if e["type"] == "badge"}
    assert badges == set(range(0x880, 0x890))                                # hns flags_hns.h:1238-1253
    for check in ("starter table found", "flag bases from the profile", "rival starter variants tagged",
                  "league from scripts", "world graph obstacle scripts found",
                  "rotating gate tables and puzzles found by content"):
        assert f"- PASS {check}" in ext.report, check


@needs_rom
def test_checks_needing_live_discovery_are_not_applicable(ext):
    assert "- N/A sb1.vars from the variable functions' literal pools" in ext.report
    assert "- N/A in-game trade table from GetInGameTradeSpeciesInfo's pool" in ext.report
    assert "--only saveblock" in ext.report


# -- fix round 1 (D-528 review, D-529) ------------------------------------------------------------------------------

def test_heal_table_found_by_a_mapsec_indexed_vote():
    from pipeline.rom.extract.fly import find_heal_table
    maps = [{"group": 0, "num": n, "mapsec": 20 + n} for n in range(10)] + [{"group": 1, "num": 1, "mapsec": 3}]
    data = bytearray(0x400)
    base = 0x100
    for n in range(10):                                   # towns at mapsecs 20-29, zeros below (designated init)
        data[base + 3 * (20 + n):base + 3 * (21 + n)] = bytes((0, n, 40 + n))
    t = find_heal_table(bytes(data), maps)
    assert t["addr"] == ROM_BASE + base and t["entries"][20] == (0, 0, 40) and t["entries"][3] is None


def test_fly_locations_give_each_town_its_flag():
    from pipeline.rom.extract.fly import find_fly_locations
    ents = [(5, 0x8F0 + k, 63 + k) for k in range(8)] + [(5, 0x900, 20)]
    data = b"\xff" * 16 + b"".join(struct.pack("<IHH", *e) for e in ents) + b"\xff" * 16
    out = find_fly_locations(data, set(range(63, 71)) | {20})
    assert out["addr"] == ROM_BASE + 16 and out["flags"][63] == 0x8F0 and out["flags"][20] == 0x900
    assert "not_found" in find_fly_locations(data, {20})


def test_several_game_clear_maps_and_no_rule_pick_no_league(monkeypatch):
    import pipeline.rom.extract.story as st
    import pipeline.world.graph as graph
    from pipeline.rom.extract.script import Cmd
    gc = Cmd(0, 0x25, "special", [st.SPECIAL_GAME_CLEAR], 3)
    scripts = {0x100: [gc], 0x200: [gc]}
    monkeypatch.setattr(graph, "event_scripts", lambda r, p, m: [{"map": "1.0", "script": 0x100},
                                                                {"map": "2.0", "script": 0x200}])
    monkeypatch.setattr(st, "walk", lambda r, a, c, s: SimpleNamespace(cmds=scripts[a]))
    monkeypatch.setattr(st, "cmds_for", lambda p: {})
    rom = SimpleNamespace(contains=lambda a: True)
    prof = SimpleNamespace(rom_tables={})
    f = st.boss_facts(rom, prof, [], [], None)
    assert f["league_map"] is None and f["champion"] == [] and "2 GameClear maps" not in f["league_basis"]
    assert st.boss_facts(rom, prof, [], [], None, {"league_map": "2.0"})["league_map"] == "2.0"
    # two GameClear maps a battle script warps to: still no league, and the basis names both
    scripts |= {0x300: [Cmd(0, 0x39, "warp", [1, 0, 0, 0, 0], 8)], 0x400: [Cmd(0, 0x39, "warp", [2, 0, 0, 0, 0], 8)]}
    monkeypatch.setattr(graph, "event_scripts", lambda r, p, m: [{"map": "1.0", "script": 0x100},
                                                                {"map": "2.0", "script": 0x200},
                                                                {"map": "3.0", "script": 0x300},
                                                                {"map": "3.1", "script": 0x400}])
    events = [{"type": "trainer_battle", "trainer": t, "script": f"0x{s:X}", "map": m}
              for t, s, m in ((1, 0x300, "3.0"), (2, 0x400, "3.1"))]
    f = st.boss_facts(rom, prof, [], events, None)
    assert f["league_map"] is None and f["champion"] == [] and "2 GameClear maps" in f["league_basis"]


@needs_rom
def test_league_is_the_johto_elite_four_after_badge_8(ext):
    segs = [(s["id"], s["boss"]) for s in ext.bosses["segments"]]
    assert segs[7] == ("badge-8", "clair-422")                    # anchors.json story.badge_boss (shrine quiz)
    assert [b for _i, b in segs[8:13]] == ["will-433", "koga-439", "bruno-435", "karen-437", "lance-441"]
    assert [i for i, _b in segs[13:]] == [f"badge-{n}" for n in range(9, 17)]
    assert [s["index"] for s in ext.bosses["segments"]] == list(range(len(segs)))
    assert "- PASS league from scripts" in ext.report and "Hall of Fame map 21.6" in ext.report


@needs_rom
def test_fly_caps_field_moves_and_hm_gates(ext):
    assert "- PASS fly destinations found" in ext.report
    assert "- N/A caps vs ROM: the engine has no level cap: B_LEVEL_CAP_TYPE is LEVEL_CAP_NONE" in ext.report
    assert "- PASS field-move rule read from the obstacle scripts" in ext.report and "one rule per move" in ext.report
    assert "- PASS field-move badges from gFieldMoveInfo" in ext.report and "Surf badge 4" in ext.report     # D-534
    # the received-HM flags keep both checks; Strength's goto_if_set FLAG_SYS_USE_STRENGTH bypass is no requirement
    assert "Cut HM and party_knows (checkpartymove, also checkflag 0x1F5)" in ext.report
    assert "Strength HM and party_knows (checkitem+checkpartymove);" in ext.report
    line = next(x for x in ext.report.splitlines() if "every HM gate has an HM item" in x)
    # read with 640 primary metatiles (D-536) H&S has no Mach or Acro bike tile, so no Mach Bike gate to close
    assert line.startswith("- PASS") and "Dive gates are absent" in line and "Mach Bike" not in line
    assert "- FAIL" not in ext.report
    nb = next(d for d in ext.fly["destinations"] if d["mapsec"] == 63)
    assert (nb["map"], nb["heal_location"], nb["visited_flag"]) == ("0.0", 43, 0x8F0)     # hns flags_hns.h:1299


def _bike_ctx(secondary: dict[int, int], names: dict[int, str], given: set[int]):
    """A 1.15.2 ctx whose item table holds `secondary` (id -> secondaryId) at the layout's offset."""
    from pipeline.rom.layout import load_layout
    lay = load_layout(HNS_PROFILE)
    stride, off = lay.structs["item"]["size"], lay.structs["item"]["secondary_id"]
    data = bytearray(0x100 + 800 * stride)
    for i, v in secondary.items():
        struct.pack_into("<H", data, 0x100 + i * stride + off, v)
    items = {str(i): {"id": i, "name": names.get(i, f"Item {i}"), "field_use_func": "0x0816D6E9",
                      "sources": [{"map": "1.0"}] if i in given else []} for i in secondary}
    prof = SimpleNamespace(**vars(HNS_PROFILE), rom_tables={"items": {"addr": f"0x{ROM_BASE + 0x100:08X}",
                                                                      "stride": stride}})
    return SimpleNamespace(profile=prof, rom=RomImage.from_bytes(bytes(data)), data={"items": items})


def test_a_renamed_bike_that_rides_mach_never_closes_the_gate():
    from pipeline.rom.extract.reach import _closed_in_rom
    # no item is named "Mach Bike"; the given bike (the engine's ITEM_BICYCLE id) is a STANDARD_BIKE: Mach gates open
    ctx = _bike_ctx({706: 2, 707: 0, 708: 1}, {706: "Bike", 707: "Fast Bike", 708: "Jump Bike"}, {706})
    assert "Mach Bike" not in _closed_in_rom(ctx, ["Mach Bike"])
    ctx = _bike_ctx({706: 0, 707: 0, 708: 1}, {706: "Bike", 707: "Fast Bike", 708: "Jump Bike"}, {706})
    assert "Mach Bike" not in _closed_in_rom(ctx, ["Mach Bike"])
    # H&S: the only given bike is ACRO_BIKE (hns src/data/items.h ITEM_BICYCLE secondaryId IS_HNS ? ACRO_BIKE)
    ctx = _bike_ctx({706: 1, 707: 0, 708: 1}, {706: "Bike"}, {706})
    assert "706 secondaryId 1" in _closed_in_rom(ctx, ["Mach Bike"])["Mach Bike"]
    # no bike item found by the engine ids: no rule, the gate stays missing
    ctx = _bike_ctx({5: 0}, {5: "Bike"}, {5})
    assert _closed_in_rom(ctx, ["Mach Bike"]) == {}


def test_dive_closes_only_when_the_tm_data_was_read():
    from pipeline.rom.extract.reach import _closed_in_rom
    ctx = lambda items: SimpleNamespace(profile=HNS_PROFILE, data={"items": items})     # noqa: E731
    assert _closed_in_rom(ctx(None), ["Dive"]) == {}                         # items.json not written
    assert _closed_in_rom(ctx({"1": {"id": 1, "name": "Potion"}}), ["Dive"]) == {}   # no TM data
    tms = {"1": {"id": 1, "tm_move_name": "Surf"}}
    assert "Dive" in _closed_in_rom(ctx(tms), ["Dive"])
    assert _closed_in_rom(ctx(tms | {"2": {"id": 2, "tm_move_name": "Dive"}}), ["Dive"]) == {}


def test_a_trainer_mon_is_read_at_the_layouts_party_mon_offsets():
    from pipeline.rom.extract.trainers import _decode_mon
    P = {"nickname": 0, "evs": 4, "ivs": 8, "moves": 12, "species": 22, "held_item": 20, "ability": 24, "level": 27,
         "nature": [26, 0, 5]}                       # species and item swapped, level and nature moved
    data = bytearray(0x100 + 32)
    struct.pack_into("<4H", data, 0x100 + 12, 33, 0, 0, 0)
    struct.pack_into("<HHH", data, 0x100 + 20, 7, 25, 0)
    data[0x100 + 26], data[0x100 + 27] = 3, 12
    named = lambda kind, x: f"{kind} {x}"          # noqa: E731
    lk = SimpleNamespace(species_name=lambda sp: f"sp {sp}", named=named, abilities=lambda sp: None,
                         learnset=lambda sp: [])
    ctx = SimpleNamespace(rom=RomImage.from_bytes(bytes(data)), profile=SimpleNamespace(mechanics={}),
                          report=SimpleNamespace(undecoded=lambda *a: None))
    m = _decode_mon(ctx, lk, ROM_BASE + 0x100, P)
    assert (m["species"], m["item"], m["level"], m["nature"], m["moves"]) == (25, 7, 12, "Adamant", [33])


@needs_rom
def test_the_region_map_index_anchor_holds_on_hns_and_a_wrong_index_is_refused():
    from pipeline.rom.extract.maps import find_region_map_names
    rom = RomImage(ROM_FILES[0])
    names = json.loads((rom_dir(HNS) / "anchors.json").read_text())["region_map_names"]["names"]
    assert find_region_map_names(rom, names, 63)["addr"] == 0x08D55DEC
    assert "off the 28x15 region map" in find_region_map_names(rom, names, 70)["not_found"]


@needs_rom
def test_the_badge_count_marts_get_nine_stocks_without_the_items_of_one_table_only(ext):
    # hns src/shop.c: sShopInventories[0..8]; sShopInventories_PC (a challenge setting) adds Ether, Elixir and the Max ones
    clerks: dict = {}
    for e in ext.events:
        if e["type"] == "shop" and "badges" in e:
            clerks.setdefault((e["map"], e["object_id"]), []).append([i["item_name"] for i in e["items"]])
    assert clerks and all([len(s) for s in c] == [9, 11, 12, 13, 13, 16, 17, 19, 20] for c in clerks.values())
    assert not {"Ether", "Max Ether", "Elixir", "Max Elixir"} & {n for c in clerks.values() for s in c for n in s}


@needs_rom
def test_hidden_item_flags_start_where_the_roms_code_says(ext):
    """hns constants/flags_hns.h: FLAG_HIDDEN_ITEMS_START = HNS_ITEM_BALL_START 0xEA, read from the ROM's three FlagGet calls."""
    from pipeline.rom.extract.scan import badge_flags
    hid = {e["flag"]: e for e in ext.events if e["type"] == "hidden_item"}
    assert len(hid) == 144 and all(f == e["hidden_item_id"] + 0xEA and e["flag_basis"] == "rom" for f, e in hid.items())
    assert "adds 0xea to the bg event's id before FlagGet at 0x0813749a, 0x0816d966, 0x0816db34" in ext.report
    other = {e["flag"] for e in ext.events if e["type"] != "hidden_item" and isinstance(e.get("flag"), int)}
    # the game's own map data gives these three the flag of an item ball in the same forest (hns ViridianForest_hns/map.json)
    assert {(f, hid[f]["map_name"]) for f in set(hid) & other} == {(f, "Viridian Forest") for f in (400, 404, 405)}
    assert max(hid) < 0x500 and not set(hid) & set(badge_flags(ext.profile))       # below every trainer flag


@needs_rom
def test_the_shared_rocks_items_are_no_gifts_and_plain_item_balls_are_gates_of_their_own(ext):
    rocks = [e for e in ext.events if e["type"] == "obstacle_item"]
    assert {e["item_name"] for e in rocks} == {"Yellow Shard", "Green Shard", "Red Shard", "Blue Shard", "Heart Scale"}
    assert {(e["script"], e["obstacle"], e["choice"]) for e in rocks} == {("0x083503FC", "rock_smash", True)}
    assert not any(e["script"] == "0x083503FC" for e in ext.events if e["type"] == "gift_item")
    gates = [e["gate"] for e in ext.graph["edges"] if e["gate"]]
    balls = {e["flag"] for e in ext.events if e["type"] == "item_ball"}
    ball_gates = {int(g.split(":")[1]) for g in gates if g.startswith("item_ball:")}
    assert ball_gates and ball_gates <= balls
    # the Machine Part's script does more than hand it over, so its object stays a story gate, as Team Rocket's (flag 140) do
    assert balls & {int(g.split(":")[1]) for g in gates if g.startswith("flag_clear:")} == {467} and "flag_clear:140" in gates
