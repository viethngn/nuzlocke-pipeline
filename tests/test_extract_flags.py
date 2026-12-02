"""flag_setters: who sets each flag (setflag, removeobject of a flagged object), with what the script checks first."""
import struct

from pipeline.rom.extract.flags import flag_setters, step_flag_setters
from tests.test_extract_scan import ROM_FILE, SEAGLASS, B, a, ctx_for, mi, needs_rom, obj

VAR_RESULT = 0x800D


def coord(x, y, var, value, script):
    return struct.pack("<hhBBHHHI", x, y, 4, 0, var, value, 0, a(script))


def checkitem(i):        # checkitem i, 1; compare_var_to_value VAR_RESULT, 1
    return b"\x47" + struct.pack("<HH", i, 1) + b"\x21" + struct.pack("<HH", VAR_RESULT, 1)


def goto_if(cond, off):
    return b"\x06" + bytes([cond]) + struct.pack("<I", a(off))


def checkflag(f):
    return b"\x2b" + struct.pack("<H", f)


def setflag(f):
    return b"\x29" + struct.pack("<H", f)


def removeobject(i):
    return b"\x53" + struct.pack("<H", i)


END = 0x3000            # a lone `end`
S1, S2, S3, S4, S5 = 0x3100, 0x3200, 0x3300, 0x3400, 0x3500


def build():
    b = B()
    b.put(END, b"\x02")
    b.put(S1, checkitem(20) + goto_if(5, END) + setflag(882) + b"\x02")             # not held (ne 1) -> end
    b.put(S2, setflag(819) + b"\x2a" + struct.pack("<H", 901) + b"\x02")             # clearflag 901
    b.put(S3, removeobject(3) + removeobject(0x800F) + removeobject(0x8004) + b"\x02")
    b.put(S4, checkflag(50) + goto_if(1, END) + checkflag(51) + goto_if(0, END) + setflag(61) + b"\x02")
    b.put(S5, checkflag(52) + goto_if(1, S5 + 0x40) + checkitem(21) + goto_if(5, END) + setflag(70) + b"\x02")
    b.put(S5 + 0x40, setflag(70) + b"\x02")                                         # also set without item 21
    b.events(objs=[obj(1, 5, 5, S1), obj(2, 6, 6, S3, flag=901), obj(3, 7, 7, S4, flag=900),
                   obj(4, 8, 8, S5)], coords=[coord(14, 18, 0x40BF, 0, S2)])
    return b


def run():
    ctx = ctx_for(build(), [mi(group=9, num=0, events=0x1000)])
    return flag_setters(ctx.rom, ctx.profile, ctx.data["maps"])[0]


def test_an_object_script_that_checks_an_item_then_sets_the_flag():
    assert run()["setters"]["882"] == [{"map": "9.0", "source": "object", "at": [5, 5], "local_id": 1,
                                        "script": f"0x{a(S1):08X}", "how": "setflag",
                                        "needs": {"items": [20], "flags": [], "var": None}}]


def test_a_coord_event_carries_its_var_and_value():
    (r,) = run()["setters"]["819"]
    assert (r["source"], r["at"], r["local_id"], r["needs"]) == (
        "coord", [14, 18], None, {"items": [], "flags": [], "var": [0x40BF, 0]})


def test_removeobject_sets_the_hide_flag_of_that_object_and_the_last_talked_one_is_the_caller():
    d = run()
    assert [(r["how"], r["local_id"]) for r in d["setters"]["900"]] == [("removeobject", 2)]
    assert [(r["how"], r["local_id"]) for r in d["setters"]["901"]] == [("removeobject", 2)]   # 0x800F: itself
    assert d["hide_flag_of"]["900"] == [{"map": "9.0", "local_id": 3, "at": [7, 7]}]
    (u,) = d["unknown"]
    assert (u["how"], u["object"], u["local_id"]) == ("removeobject", "var 0x8004", 2)


def test_needs_reads_which_way_each_branch_goes():
    d = run()
    assert d["setters"]["61"][0]["needs"]["flags"] == [51]          # 50 must be clear: not a need
    assert d["setters"]["70"][0]["needs"] == {"items": [], "flags": [], "var": None}   # set on two paths


def test_the_step_writes_flag_setters_json(monkeypatch):
    written = {}
    monkeypatch.setattr("pipeline.rom.extract.flags.write_json", lambda rid, name, data: written.setdefault(name, data))
    ctx = ctx_for(build(), [mi(group=9, num=0, events=0x1000)])
    step_flag_setters(ctx)
    assert set(written["flag_setters"]) == {"setters", "clearers", "hide_flag_of", "unknown"}
    assert any(k == "flag setter" for k, _a, _d in ctx.report.undecoded_items)


@needs_rom
def test_the_five_flags_of_the_survey_on_seaglass():
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.world.rom_image import RomImage

    profile, rom = load_profile(SEAGLASS), RomImage(ROM_FILE)
    d, _ = flag_setters(rom, profile, list_maps(rom, profile))
    s = d["setters"]
    assert {(r["map"], r["local_id"], r["how"]) for r in s["882"]} == {("9.0", 1, "setflag")}
    assert s["882"][0]["needs"]["flags"] == []                       # its four checkflags must be clear
    assert ("0.25", "coord", (7, 85)) in {(r["map"], r["source"], tuple(r["at"])) for r in s["837"]}
    assert ("0.2", 6, "removeobject") in {(r["map"], r["local_id"], r["how"]) for r in s["804"]}
    assert [(r["map"], r["at"], r["needs"]["var"]) for r in s["819"]] == [("24.0", [14, 18], [0x40BF, 0])]
    assert [(r["map"], r["local_id"], r["needs"]["items"]) for r in s["969"]] == [("0.4", 6, [735])]
    assert len(d["hide_flag_of"]["882"]) == 11


def test_a_map_script_table_entry_keeps_its_var_and_value():
    b = build()
    tbl, sc = 0x2100, 0x3600
    b.put(sc, setflag(830) + b"\x02")
    b.put(0x2000, b"\x02" + struct.pack("<I", a(tbl)) + b"\x00")                 # type 2: on-frame table
    b.put(tbl, struct.pack("<HHI", 0x408E, 1, a(sc)) + bytes(8))                   # runs while var 0x408E == 1
    ctx = ctx_for(b, [mi(group=9, num=0, events=0x1000, scripts=0x2000)])
    (r,) = flag_setters(ctx.rom, ctx.profile, ctx.data["maps"])[0]["setters"]["830"]
    assert (r["source"], r["needs"]["var"]) == ("map_script", [0x408E, 1])


def test_an_unknown_opcode_is_reported_at_its_address(monkeypatch):
    monkeypatch.setattr("pipeline.rom.extract.flags.write_json", lambda *a: None)
    b = build()
    b.put(0x3600, b"\xe5")
    b.events(coords=[coord(1, 1, 0x40BF, 0, 0x3600)])
    ctx = ctx_for(b, [mi(group=9, num=0, events=0x1000)])
    step_flag_setters(ctx)
    assert [ad for k, ad, _d in ctx.report.undecoded_items if k == "script opcode"] == [a(0x3600)]


def test_a_clearflag_is_a_clearer_not_a_setter():
    d = run()
    (r,) = d["clearers"]["901"]
    assert (r["map"], r["source"], r["at"], r["how"]) == ("9.0", "coord", [14, 18], "clearflag")
    assert r["needs"] == {"items": [], "flags": [], "var": [0x40BF, 0]}
    assert all(r["how"] != "clearflag" for rows in d["setters"].values() for r in rows)


def setobjectxy(op, who, x, y):       # setobjectxy (0x57) / setobjectxyperm (0x63): local id, x, y
    return bytes([op]) + struct.pack("<HHH", who, x, y)


def moved_rows():
    b = B()
    b.put(END, b"\x02")
    last = 0x800F           # VAR_LAST_TALKED
    b.put(0x3100, setflag(10) + setobjectxy(0x63, last, 4, 9) + setobjectxy(0x63, 1, 3, 3) + b"\x02")   # 2 tiles
    b.put(0x3200, setflag(11) + setobjectxy(0x57, 2, 6, 6) + b"\x02")           # setobjectxy in an object script
    b.put(0x3300, setflag(12) + setobjectxy(0x63, 3, 0x4001, 5) + b"\x02")     # the x comes from a variable
    b.put(0x3400, setobjectxy(0x57, 4, 7, 8) + b"\x02")                           # setobjectxy in a map script
    b.put(0x3500, setflag(13) + b"\x02")
    tbl = 0x2100
    b.put(0x2000, b"\x02" + struct.pack("<I", a(tbl)) + b"\x00")
    b.put(tbl, struct.pack("<HHI", 0x408E, 1, a(0x3400)) + bytes(8))
    b.events(objs=[obj(1, 5, 5, 0x3100), obj(2, 6, 6, 0x3200), obj(3, 7, 7, 0x3300), obj(4, 8, 8, 0x3500)])
    ctx = ctx_for(b, [mi(group=9, num=0, events=0x1000, scripts=0x2000)])
    return flag_setters(ctx.rom, ctx.profile, ctx.data["maps"])[0]["setters"]


def test_setobjectxyperm_adds_moved_to_to_the_object_row_resolving_the_last_talked_object():
    (r,) = moved_rows()["10"]
    # 0x800F is the caller (object 1): both moves land on it, sorted
    assert (r["local_id"], r["at"], r["moved_to"]) == (1, [5, 5], [[3, 3], [4, 9]])


def test_setobjectxy_in_an_object_script_is_not_a_move():
    (r,) = moved_rows()["11"]
    assert "moved_to" not in r


def test_a_move_given_through_a_variable_is_skipped():
    (r,) = moved_rows()["12"]
    assert "moved_to" not in r


def test_setobjectxy_in_a_map_script_moves_the_object_of_its_map():
    (r,) = moved_rows()["13"]
    assert (r["local_id"], r["at"], r["moved_to"]) == (4, [8, 8], [[7, 8]])
