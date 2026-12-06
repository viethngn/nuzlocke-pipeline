"""M6 Task 7a: the vanilla script decoding (opcode table, item balls, hidden items, gifts, starters, trainer battles,
battle text and battle script facts) on a temp copy of the Emerald rom dir after a full `run_extract`.

Expected values are pret/pokeemerald @ acea1ac (.scratch/pret/pokeemerald), file cited per assertion. Never writes into
roms/emerald-us-f3ae0881 (every rom_dir is patched to the temp dir). The one check Task 8 will make pass is a strict
xfail at the bottom.
"""
import copy
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir

EMERALD = "emerald-us-f3ae0881"
ROM_FILES = sorted((rom_dir(EMERALD) / "rom").glob("*.gba"))
pytestmark = pytest.mark.skipif(not ROM_FILES, reason="Emerald ROM not present")
PRET = Path(__file__).resolve().parents[1] / ".scratch" / "pret" / "pokeemerald"
needs_pret = pytest.mark.skipif(not PRET.exists(), reason="pret checkout absent")
DATA = Path(__file__).resolve().parents[1] / "pipeline" / "rom" / "data"


# -- opcode table (no ROM needed) -----------------------------------------------------------

def _pret_cmd_names() -> list[str]:
    """ScrCmd_<name> of every entry of pret data/script_cmd_table.inc, in opcode order (0x00..0xE2)."""
    text = (PRET / "data" / "script_cmd_table.inc").read_text()
    return re.findall(r"^\s*script_cmd_table_entry\s+\w+\s+ScrCmd_(\w+)", text, re.M)


def test_cmds_for_vanilla_differs_from_expansion_exactly_at_five_opcodes():
    from pipeline.rom.extract.script import cmds_for
    van, exp = cmds_for(SimpleNamespace(layout="vanilla")), cmds_for(SimpleNamespace(layout="expansion"))
    assert {op for op in van.keys() | exp.keys() if van.get(op) != exp.get(op)} == {0x79, 0xAA, 0xB6, 0xE3, 0xE4}
    # pret asm/macros/event.inc: givemon (species u16, level u8, item u16, 2 x .4byte 0, .byte 0), createvobject
    # (graphicsId .byte, id .byte, x, y .2byte, elevation, direction), setwildbattle (species u16, level u8, item u16)
    assert van[0x79] == {"name": "givemon", "args": ["half", "byte", "half", "word", "word", "byte"]} and 0x79 not in exp
    assert van[0xAA] == {"name": "createvobject", "args": ["byte", "byte", "half", "half", "byte", "byte"]}
    assert exp[0xAA]["args"][0] == "half"
    assert van[0xB6] == {"name": "setwildbattle", "args": ["half", "byte", "half"]}
    assert exp[0xB6]["args"] == ["half", "byte", "half", "half", "byte", "half"]
    assert 0xE3 not in van and 0xE4 not in van and exp[0xE3]["name"] == "dynmultichoice" and 0xE4 in exp


def test_expansion_table_unchanged_for_an_expansion_or_unset_layout():
    from pipeline.rom.extract.script import CMDS_JSON, cmds_for, load_cmds
    base = load_cmds(CMDS_JSON)
    assert cmds_for(SimpleNamespace(layout="expansion")) == base
    assert cmds_for(SimpleNamespace(layout=None)) == base and cmds_for(SimpleNamespace()) == base
    assert len(base) == 228 and max(base) == 0xE4


@needs_pret
def test_vanilla_table_has_pret_opcode_count_and_names():
    # pret data/script_cmd_table.inc: 227 entries (last 0xE2 bufferitemnameplural, line 244), then gScriptCmdTableEnd
    from pipeline.rom.extract.script import cmds_for
    van = cmds_for(SimpleNamespace(layout="vanilla"))
    names = _pret_cmd_names()
    assert sorted(van) == list(range(len(names))) == list(range(0xE3))
    alias = {0x50: "applymovement_map", 0x52: "waitmovement_map", 0x54: "removeobject_map", 0x56: "addobject_map"}
    for op, fn in enumerate(names):    # opcodes 0xC7-0xCC, 0xD0 are nop1 in pret's table: their macros keep old names
        if fn != "nop1" and op not in alias:
            assert van[op]["name"] == fn, (hex(op), fn, van[op]["name"])
    assert van[0x7A]["name"] == "giveegg" and van[0x5C]["name"] == "trainerbattle"


# -- the run ----------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def ex_run(tmp_path_factory):
    """tables + a full run_extract (all steps) on a temp copy; plus a second scan whose decoder is wrapped to record
    every trainerbattle type byte it decodes."""
    import pipeline.cli as cli
    import pipeline.rom.extract as ex
    import pipeline.rom.extract.output as out
    import pipeline.rom.extract.script as script
    import pipeline.rom.profile as pm
    from pipeline.rom.extract.output import Report
    from pipeline.rom.extract.scan import Scanner, scan
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage

    def real_state():     # real onboarding output may already exist: the run must leave it exactly as it was
        return sorted((str(f), f.stat().st_mtime_ns) for f in (rom_dir(EMERALD) / "extracted").rglob("*"))
    real_profile, real_extracted = (rom_dir(EMERALD) / "profile.json").read_bytes(), real_state()
    tmp = tmp_path_factory.mktemp("emerald")
    (tmp / "rom").mkdir()
    (tmp / "rom" / ROM_FILES[0].name).symlink_to(ROM_FILES[0].resolve())
    shutil.copy(rom_dir(EMERALD) / "profile.json", tmp / "profile.json")
    mp = pytest.MonkeyPatch()
    for mod in (cli, ex, out, pm):
        mp.setattr(mod, "rom_dir", lambda i: tmp)
    seen = {}
    base_ctx = ex.ExtractCtx

    class SeenReport(Report):         # run_extract builds its own Report and ctx: keep them for the assertions
        def __init__(self):
            super().__init__()
            seen["report"] = self

    class SeenCtx(base_ctx):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            seen["ctx"] = self
    mp.setattr(ex, "Report", SeenReport)
    mp.setattr(ex, "ExtractCtx", SeenCtx)
    try:
        assert cli.cmd_tables(type("A", (), {"rom_id": EMERALD, "json": False})()) == 0
        assert ex.run_extract(EMERALD, None) == 0
        ctx, report = seen["ctx"], seen["report"]
        read = lambda n: json.loads((tmp / "extracted" / f"{n}.json").read_text())
        events = read("script_events")
        md = (tmp / "extracted" / "extraction_report.md").read_text()

        types, real_decode = [], script.decode_at

        def spy(rom, addr, cmds):
            c = real_decode(rom, addr, cmds)
            if c is not None and c.name == "trainerbattle":
                types.append(c.args[0])
            return c
        mp.setattr(script, "decode_at", spy)
        rom2 = RomImage(tmp / "rom" / ROM_FILES[0].name)     # a fresh image: walk() caches per image, the spy must run
        ctx2 = base_ctx(EMERALD, rom2, ctx.profile, RomTables(rom2, ctx.profile), Report())
        ctx2.data = {"maps": ctx.data["maps"], "trainers": copy.deepcopy(ctx.data["trainers"])}
        scan(ctx2)
        whole = ctx2.data["_scan"]
        petal = Scanner(ctx2)
        for m in ctx.data["maps"]:
            if (m.group, m.num) == (0, 0) or m.group == 8:    # Petalburg City and group 8 (pret map_groups.json IndoorPetalburg)
                petal.scan_map(m)
        yield SimpleNamespace(ctx=ctx, report=report, events=events, md=md, profile=pm.load_profile(EMERALD), rom=ctx.rom,
                              scan=whole, petal=petal, tb_types=types, read=read, tmp=tmp)
    finally:
        mp.undo()
        assert (rom_dir(EMERALD) / "profile.json").read_bytes() == real_profile
        assert real_state() == real_extracted                     # nothing leaked into the real rom dir


def of(w, kind, **kw):
    return [e for e in w.events if e["type"] == kind and all(e.get(k) == v for k, v in kw.items())]


def _flags() -> dict[str, int]:
    """pret include/constants/flags.h values: `#define FLAG_X 0x..` and `(FLAG_HIDDEN_ITEMS_START + 0x..)`."""
    out: dict[str, int] = {}
    for m in re.finditer(r"#define (FLAG_\w+)\s+(0x[0-9A-Fa-f]+|\(FLAG_\w+ \+ 0x[0-9A-Fa-f]+\))",
                         (PRET / "include/constants/flags.h").read_text()):
        if m[2].startswith("("):
            base, off = re.match(r"\((\w+) \+ (0x\w+)\)", m[2]).groups()
            out[m[1]] = out[base] + int(off, 16)
        else:
            out[m[1]] = int(m[2], 16)
    return out


def _pret_maps():
    return [(p.parent.name, json.loads(p.read_text())) for p in sorted((PRET / "data/maps").glob("*/map.json"))]


# (2) starters ------------------------------------------------------------------------------

def test_starter_choice_is_treecko_torchic_mudkip(ex_run):
    # pret src/starter_choose.c sStarterMon {SPECIES_TREECKO, SPECIES_TORCHIC, SPECIES_MUDKIP}, level 5 (:23-27, :230);
    # the bag is on Route 101 (data/maps/Route101/scripts.inc)
    st = [e for e in ex_run.events if e["type"] == "gift_mon" and e.get("starter")]
    assert [(e["species_name"], e["level"], e["map_name"], e["choice"]) for e in st] == \
        [("TREECKO", 5, "Route 101", True), ("TORCHIC", 5, "Route 101", True), ("MUDKIP", 5, "Route 101", True)]
    assert len({e["script"] for e in st}) == 1
    assert "starter table found" in ex_run.md and "species [277, 280, 283]" in ex_run.md


# (3) item balls and hidden items -------------------------------------------------------------

def test_item_balls_162_with_known_balls(ex_run):
    balls = of(ex_run, "item_ball")
    assert len(balls) == 162
    r102 = [(e["item_name"], e["flag"]) for e in balls if e["map_name"] == "Route 102"]
    assert r102 == [("POTION", 0x3E8)]                       # pret flags.h:1053 FLAG_ITEM_ROUTE_102_POTION
    r103 = {e["item_name"]: e["flag"] for e in balls if e["map_name"] == "Route 103"}
    assert r103 == {"GUARD SPEC.": 0x45A, "PP UP": 0x471}    # flags.h:1167 / :1190


@needs_pret
def test_item_ball_flags_match_pret_map_objects(ex_run):
    # every flagged OBJ_EVENT_GFX_ITEM_BALL object of pret's map.json files (174) minus the ones that are not
    # `finditem` balls: the Poke Ball objects that give a Pokemon (their flags are on gift_mon / static_mon events)
    # and three decorations (FLAG_HIDE_CONTEST_POKE_BALL, ..._BRENDANS_HOUSE_2F_POKE_BALL, ..._MAYS_HOUSE_2F_POKE_BALL)
    flags = _flags()
    pret = {flags[o["flag"]] for _n, m in _pret_maps() for o in m.get("object_events", [])
            if o["graphics_id"] == "OBJ_EVENT_GFX_ITEM_BALL" and o["flag"] != "0"}
    got = {e["flag"] for e in of(ex_run, "item_ball")}
    mon_flags = {e["flag"] for e in ex_run.events if e["type"] in ("gift_mon", "static_mon") and "flag" in e}
    decorations = {flags["FLAG_HIDE_CONTEST_POKE_BALL"], flags["FLAG_HIDE_LITTLEROOT_TOWN_BRENDANS_HOUSE_2F_POKE_BALL"],
                   flags["FLAG_HIDE_LITTLEROOT_TOWN_MAYS_HOUSE_2F_POKE_BALL"]}
    assert len(pret) == 174 and got <= pret
    assert pret - got == decorations | (mon_flags & pret), sorted(pret - got)
    assert len(got) == len(of(ex_run, "item_ball"))           # one event per flag


def test_hidden_items_112_and_route_104(ex_run):
    hid = of(ex_run, "hidden_item")
    assert len(hid) == 112 and len({e["flag"] for e in hid}) == 112
    r104 = {(e["item_name"], e["flag"], e["x"], e["y"]) for e in hid if e["map_name"] == "Route 104"}
    # pret data/maps/Route104/map.json bg_events; flags.h:583-634 FLAG_HIDDEN_ITEMS_START (0x1F4) + 0x25/0x2C/0x3E/0x55/0x58
    assert r104 == {("SUPER POTION", 544, 7, 6), ("POKé BALL", 562, 3, 9), ("POTION", 537, 14, 55),
                    ("ANTIDOTE", 585, 16, 72), ("HEART SCALE", 588, 16, 64)}
    assert {e["flag_basis"] for e in hid} == {"prior"}


@needs_pret
def test_hidden_item_flags_and_items_match_pret_everywhere(ex_run):
    flags = _flags()
    block = re.search(r"\benum\s*\{(.*?)\n\};?", (PRET / "include/constants/items.h").read_text(), re.S)[1]
    items = {t.strip(): i for i, t in enumerate(re.sub(r"//[^\n]*", "", block).split(",")) if t.strip().startswith("ITEM_")}
    assert items["ITEM_POTION"] == 13 and items["ITEM_NONE"] == 0              # items.h enum order
    tms = re.findall(r"F\((\w+)\)", re.search(r"FOREACH_TM\(F\)(.*?)\n\n", (PRET / "include/constants/tms_hms.h").read_text(), re.S)[1])
    items |= {f"ITEM_TM_{m}": items[f"ITEM_TM{i + 1:02d}"] for i, m in enumerate(tms)}   # tms_hms.h order = TM01..TM50
    pret = {flags[b["flag"]]: items[b["item"]] for _n, m in _pret_maps()
            for b in m.get("bg_events", []) if b["type"] == "hidden_item"}
    got = {e["flag"]: e["item"] for e in of(ex_run, "hidden_item")}
    assert set(got) == set(pret) and len(pret) == 112                     # flags.h:545-657 (0x1F4 + 0x00..0x6F)
    assert got == pret                                                    # same item id behind every flag


# (4) trainer battles and unknown opcodes -----------------------------------------------------

def test_roxanne_trainerbattle_decodes(ex_run):
    from pipeline.rom.charmap import decode_text
    from pipeline.rom.extract.script import cmds_for, script_ptrs, walk
    ev = of(ex_run, "trainer_battle", trainer=265)
    assert {(e["trainer_name"], e["map"], e["map_name"], e["script"]) for e in ev} == \
        {("Roxanne", "11.3", "Rustboro City", "0x08212F31")}
    std = int(ex_run.profile.rom_tables["std_scripts"]["addr"], 16)
    res = walk(ex_run.rom, 0x08212F31, cmds_for(ex_run.profile), std)
    assert not res.unknown
    tb = [c for c in res.cmds if c.name == "trainerbattle"]
    # pret RustboroCity_Gym/scripts.inc:5 trainerbattle_single ... RoxanneDefeated, NO_MUSIC = type 1
    # (constants/battle_setup.h:5), local id 0; :37 trainerbattle_rematch_double = type 7 (3 pointers, no script)
    assert [(c.args[0], c.args[1], c.args[2], c.length) for c in tb] == [(1, 265, 0, 18), (7, 265, 0, 18)]
    assert script_ptrs(tb[0]) == [tb[0].args[5]] and script_ptrs(tb[1]) == []
    assert decode_text(ex_run.rom.bytes_at(tb[0].args[3], 40)).startswith("Hello, I am ROXANNE, the RUSTBORO")
    assert decode_text(ex_run.rom.bytes_at(tb[0].args[4], 12)).startswith("So…\nI lost…")


def test_trainerbattle_types_are_pret_types_only(ex_run):
    # pret include/constants/battle_setup.h:4-16: types 0..12; TB_TWO_TRAINERS (13) is an expansion type
    from pipeline.rom.extract.script import TB_TWO_TRAINERS
    assert ex_run.tb_types and set(ex_run.tb_types) <= set(range(13)) and TB_TWO_TRAINERS not in ex_run.tb_types
    assert not re.search(r"type 13|trainerbattle[^\n]*13", ex_run.md, re.I)


def test_petalburg_scripts_decode_with_no_unknown_command(ex_run):
    p = ex_run.petal
    assert p.unknown_ops == {} and not p.errors and not p.bad_ptrs, (p.unknown_ops, p.errors, p.bad_ptrs)
    ev = p.events
    # pret PetalburgCity/map.json: PetalburgCity_EventScript_ItemMaxRevive and ..._ItemEther
    assert {(e["item_name"], e["flag"]) for e in ev if e["type"] == "item_ball" and e["map"] == "0.0"} == \
        {("MAX REVIVE", 1039), ("ETHER", 1040)}
    assert [(e["item_name"], e["flag"]) for e in ev if e["type"] == "hidden_item"] == [("RARE CANDY", 595)]   # flags.h:641
    assert [(e["badge"], e["map"]) for e in ev if e["type"] == "badge"] == [(5, "8.1")]     # Balance badge, Petalburg Gym
    gym = {e["trainer"] for e in ev if e["type"] == "trainer_battle" and e["map"] == "8.1"}
    assert 269 in gym                                                # Norman, TRAINER_NORMAN_1 (opponents.h:273)


@needs_pret
def test_petalburg_gym_trainers_match_pret(ex_run):
    ids = {m[1]: int(m[2]) for m in re.finditer(r"#define (TRAINER_\w+)\s+(\d+)\b",
                                                 (PRET / "include/constants/opponents.h").read_text())}
    text = (PRET / "data/maps/PetalburgCity_Gym/scripts.inc").read_text()
    want = {ids[t] for t in re.findall(r"trainerbattle\w*\s+(TRAINER_\w+)", text)}
    got = {e["trainer"] for e in ex_run.petal.events if e["type"] == "trainer_battle" and e["map"] == "8.1"}
    assert got == want


def test_whole_rom_has_one_unknown_opcode(ex_run):
    # opcode 0xFE at 0x08209A9D on map 9.3 (Slateport Battle Tent corridor, pret SlateportCity_BattleTentCorridor): the
    # walker runs past the script's last command into data
    assert {op: sorted(a) for op, (a, _ex) in ex_run.scan.unknown_ops.items()} == {0xFE: [0x08209A9D]}
    assert ex_run.scan.unknown_ops[0xFE][1][0] == "9.3"
    scripts = [(k, a, d) for k, a, d in ex_run.report.undecoded_items if k == "script opcode"]
    assert [(a, d) for _k, a, d in scripts if "flag setters" not in d] == \
        [(0x08209A9D, "opcode 0xfe: 1 places; first on map 9.3")]
    assert {a for _k, a, _d in scripts} == {0x08209A9D}
    assert not ex_run.scan.errors and not ex_run.scan.bad_ptrs
    assert not [k for k, _a, _d in ex_run.report.undecoded_items if k in ("map pointer", "script native")]


# (5) gifts ---------------------------------------------------------------------------------------

def test_givemon_gifts_match_pret(ex_run):
    # pret data/maps/*/scripts.inc `givemon`: LittlerootTown_ProfessorBirchsLab:329,370,411 (Cyndaquil, Totodile, Chikorita
    # 5), MossdeepCity_StevensHouse:81 (Beldum 5), Route119_WeatherInstitute_2F:81 (Castform 25 + Mystic Water),
    # RustboroCity_DevonCorp_2F:142,187 (Lileep 20, Anorith 20); and the Egg: LavaridgeTown/scripts.inc:234
    # `giveegg SPECIES_WYNAUT` (an Egg is level 5: include/constants/daycare.h:17 EGG_HATCH_LEVEL)
    gifts = [e for e in ex_run.events if e["type"] == "gift_mon" and not e.get("starter")]
    got = {(e["species_name"], e["level"], e.get("item_name")): e["map_name"] for e in gifts}
    assert len(gifts) == len(got) == 8
    assert [(e["species_name"], e["level"], e["map_name"]) for e in gifts if e.get("egg")] == [("WYNAUT", 5, "Lavaridge Town")]
    assert got == {("CYNDAQUIL", 5, None): "Littleroot Town", ("TOTODILE", 5, None): "Littleroot Town",
                   ("CHIKORITA", 5, None): "Littleroot Town", ("BELDUM", 5, None): "Mossdeep City",
                   ("CASTFORM", 25, "MYSTIC WATER"): "Route 119", ("LILEEP", 20, None): "Rustboro City",
                   ("ANORITH", 20, None): "Rustboro City", ("WYNAUT", 5, None): "Lavaridge Town"}
    assert {e["map"] for e in gifts if e["species_name"] in ("LILEEP", "ANORITH")} == {"11.1"}


@needs_pret
def test_gift_and_static_mons_match_pret_scripts(ex_run):
    text = "\n".join(p.read_text() for p in (PRET / "data").rglob("*.inc"))
    gives = {(s.upper(), int(lv)) for s, lv in re.findall(r"^\s*givemon SPECIES_(\w+), (\d+)", text, re.M)}
    # `giveegg` (an Egg, level 5 = EGG_HATCH_LEVEL): the map scripts' only one is LavaridgeTown Wynaut; Pichu is the
    # Mystery Gift script data/scripts/gift_pichu.inc (run from RAM, no map object reaches it)
    mg_files = set((PRET / "data/scripts").glob("gift_*.inc"))
    mg = "\n".join(p.read_text() for p in mg_files)
    maps_text = "\n".join(p.read_text() for p in (PRET / "data").rglob("*.inc") if p not in mg_files)
    eggs = {(s.upper(), 5) for s in re.findall(r"^\s*giveegg SPECIES_(\w+)", maps_text, re.M)}
    assert eggs == {("WYNAUT", 5)} and re.findall(r"^\s*giveegg SPECIES_(\w+)", mg, re.M) == ["PICHU"]
    got = {(e["species_name"], e["level"]) for e in ex_run.events if e["type"] == "gift_mon" and not e.get("starter")}
    assert got == gives | eggs
    assert not [e for e in ex_run.events if e.get("species_name") == "PICHU"]          # Mystery Gift: no event
    statics = {(s, int(lv)) for s, lv in re.findall(r"^\s*setwildbattle SPECIES_(\w+), (\d+)", text, re.M)}
    got_s = {(e["species_name"], e["level"]) for e in ex_run.events if e["type"] == "static_mon"}
    # SUDOWOODO (BattleFrontier_OutsideEast_EventScript_WaterSudowoodo, scripts.inc:113-129, setwildbattle at :127) is
    # reached by the Wailmer Pail field effect, not by an object script; the rest is found
    assert statics - got_s == {("SUDOWOODO", 40)}
    from pipeline.rom.symbols import parse_sym, sym_file_for
    start = parse_sym(sym_file_for(ex_run.profile.sha1).read_text())["BattleFrontier_OutsideEast_EventScript_WaterSudowoodo"]
    assert start == 0x08242CFC and 0 < 0x08242D28 - start < 0x40
    assert ex_run.rom.bytes_at(0x08242D28, 4) == bytes([0xB6, 185, 0, 40])      # setwildbattle SPECIES_SUDOWOODO (185), 40
    note = [n for n in ex_run.md.splitlines() if "static_missing" in n]
    assert len(note) == 1 and "SUDOWOODO Lv40 (setwildbattle at 0x08242D28)" in note[0]
    assert note[0].count("setwildbattle at") == 1                    # and nothing else is missing


# (6) battle text and battle script facts -----------------------------------------------------------

def _ids(path: Path, prefix: str) -> dict[str, tuple[int, int]]:
    return {m[1]: (int(m[2], 0), i) for i, line in enumerate(path.read_text().splitlines(), 1)
            if (m := re.match(rf"#define ({prefix}\w+)\s+(0x[0-9A-Fa-f]+|\d+)\b", line))}


@needs_pret
def test_battle_string_ids_equal_pret():
    ids = json.loads((DATA / "pokeemerald_battle_string_ids.json").read_text())
    pret = _ids(PRET / "include/constants/battle_string_ids.h", "STRINGID_")
    # battle_string_ids.h:4 STRINGID_INTROMSG 0 ... :380 STRINGID_TRAINER2WINTEXT 380 (375 ids: numbers have gaps)
    assert list(ids["ids"].items())[0] == ("STRINGID_INTROMSG", 0) and pret["STRINGID_INTROMSG"] == (0, 4)
    assert list(ids["ids"].items())[-1] == ("STRINGID_TRAINER2WINTEXT", 380) and pret["STRINGID_TRAINER2WINTEXT"] == (380, 380)
    assert ids["ids"] == {k: v for k, (v, _l) in pret.items()} and len(ids["ids"]) == 375
    # include/battle_message.h:11-63 B_TXT_BUFF1 0x0 ... B_TXT_BUFF3 0x34 (the data keys drop the TXT_)
    ph = _ids(PRET / "include/battle_message.h", "B_TXT_")
    assert ids["placeholders"] == {"B_" + k.removeprefix("B_TXT_"): v for k, (v, _l) in ph.items()}
    assert ph["B_TXT_BUFF1"] == (0, 11) and ph["B_TXT_BUFF3"] == (0x34, 63)


@needs_pret
def test_battle_text_table_and_strings_equal_pret(ex_run):
    bt = ex_run.read("battle_text")
    # battle_string_ids.h:382,387 BATTLESTRINGS_COUNT 381, BATTLESTRINGS_TABLE_START = STRINGID_TRAINER1LOSETEXT (12):
    # 369 slots; the symbols file has gBattleStringsTable at 0x085CC270, size 0x5C4 = 369 * 4
    from pipeline.rom.symbols import parse_sym, sym_file_for
    sym = parse_sym(sym_file_for(ex_run.profile.sha1).read_text())
    assert bt["table"] == {"addr": "0x085CC270", "start": 12, "count": 369}
    assert sym["gBattleStringsTable"] == 0x085CC270 and 369 * 4 == 0x5C4
    src = (PRET / "src/battle_message.c").read_text()
    texts = {m[1]: m[2] for m in re.finditer(r'^(?:static )?const u8 (\w+)\[\] = _\("(.*?)"\);', src, re.M)}
    table = dict(re.findall(r"\[(STRINGID_\w+) - BATTLESTRINGS_TABLE_START\] = (\w+),", src))
    assert len(bt["strings"]) == 41
    for name, got in bt["strings"].items():     # pret text minus the control codes the extraction drops, \n as a newline
        want = re.sub(r"\{(WAIT_SE|PAUSE \d+|PAUSE_UNTIL_PRESS|PLAY_SE \w+)\}", "", texts[table[name]]).replace("\\n", "\n")
        assert got.replace("\\\\p", "\\p") == want, name


@needs_pret
def test_battle_script_table_and_ram_equal_symbols_and_pret(ex_run):
    from pipeline.rom.extract.battle_script import find_battle_prompt_facts
    from pipeline.rom.symbols import parse_sym, sym_file_for
    sym = parse_sym(sym_file_for(ex_run.profile.sha1).read_text())
    got = find_battle_prompt_facts(ex_run.rom, "vanilla")
    assert got is not None
    syms = {k: v[0] for k, v in got["symbols"].items()}
    # learnMoveState is gBattleScripting + 0x1F (pret struct BattleScripting, include/battle.h)
    assert syms == {"gBattlescriptCurrInstr": sym["gBattlescriptCurrInstr"],
                    "gBattleCommunication": sym["gBattleCommunication"],
                    "gBattleScripting.learnMoveState": sym["gBattleScripting"] + 0x1F}
    assert syms["gBattleCommunication"] == 0x02024332 and sym["gBattleScriptingCommandsTable"] == 0x0831BD10
    assert f"gBattleScripting 0x{sym['gBattleScripting']:08X}, learnMoveState at +0x1F" in got["evidence"][3]
    assert "gBattleScriptingCommandsTable 0x0831BD10:" in got["evidence"][0]
    # what the step saved: the same addresses in profile.symbols, and the opcodes are pret's table slots
    saved = ex_run.profile
    assert {k: saved.symbols[k].addr for k in syms} == syms
    c = (PRET / "src/battle_script_commands.c").read_text().split("gBattleScriptingCommandsTable[]", 1)[1]
    slot = {n: int(o, 16) for n, o in re.findall(r"Cmd_(\w+),\s*//(0x[0-9A-Fa-f]+)", c)}
    assert saved.mechanics["battle_prompts"]["opcodes"] == {n: slot[n] for n in
        ("yesnobox", "yesnoboxlearnmove", "yesnoboxstoplearningmove", "trygivecaughtmonnick")}
    assert saved.mechanics["battle_prompts"]["text_opcodes"] == {"endselectionscript": slot["endselectionscript"]}
    cmds = json.loads((DATA / "pokeemerald_battle_script_cmds.json").read_text())["cmds"]
    assert {name: int(k, 16) for k, name in cmds.items()} == slot and len(cmds) == 248


# (8) the report: only the known checks fail -------------------------------------------------------------

KNOWN_FAILS: dict[str, str] = {}   # check name prefix -> why it fails on vanilla now (none since Task 8)


def _check(w, prefix):
    hits = [(n, ok) for n, ok, _d in w.report.checks if n.startswith(prefix)]
    assert len(hits) == 1, (prefix, hits)
    return hits[0][1]


def test_only_the_known_checks_fail_on_vanilla(ex_run):
    failed = {n for n, ok, _d in ex_run.report.checks if not ok}
    assert {n for n in failed if not any(n.startswith(k) for k in KNOWN_FAILS)} == set(), failed
    assert _check(ex_run, "each badge flag set by exactly one script") and _check(ex_run, "map scan covered every map")


def test_every_hm_gate_has_an_hm_item(ex_run):
    assert _check(ex_run, "every HM gate has an HM item")


def test_story_caps_vs_rom(ex_run):
    assert _check(ex_run, "caps vs ROM trainer data")


def test_rotating_gates_found(ex_run):
    assert _check(ex_run, "rotating gate tables and puzzles found by content")
    assert "not_found" not in ex_run.read("rotating_gates")


def test_world_graph_obstacle_scripts_found(ex_run):
    assert _check(ex_run, "world graph obstacle scripts found") and _check(ex_run, "field-move rule read")


def test_sb1_vars_found(ex_run):
    assert _check(ex_run, "sb1.vars from the variable functions' literal pools")
