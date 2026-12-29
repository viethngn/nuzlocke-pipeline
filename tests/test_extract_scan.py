import struct
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract import scan as S
from pipeline.rom.extract.items import is_tm, tm_moves
from pipeline.rom.extract.maps import MapInfo
from pipeline.rom.extract.output import Report
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")

STD, EV, MS = 0x100, 0x1000, 0x2000      # std table, events struct, map-script table
CREATEMON = 0x08001235
ITEMS, ISTRIDE = 0x7000, 84


def a(off):
    return ROM_BASE + off


class FakeTables:
    profile = SimpleNamespace(rom_tables={"items": {"addr": a(ITEMS), "stride": ISTRIDE, "count": 12}})

    def item(self, i):
        return SimpleNamespace(name=f"Item{i}")

    def move(self, i):
        return SimpleNamespace(name=f"Move{i}")

    def species(self, i):
        return SimpleNamespace(name=f"Mon{i}")


class B:
    def __init__(self, size=0x8000):
        self.buf = bytearray(size)
        for i in range(11):
            struct.pack_into("<I", self.buf, STD + 4 * i, a(0x200))   # every std script: `end`
        self.buf[0x200] = 0x02

    def put(self, off, data):
        self.buf[off:off + len(data)] = data

    def events(self, objs=(), coords=(), bgs=(), ptr=EV):
        po, pc, pb = ptr + 0x20, ptr + 0x200, ptr + 0x300
        struct.pack_into("<4B4I", self.buf, ptr, len(objs), 0, len(coords), len(bgs), a(po), 0, a(pc), a(pb))
        for i, o in enumerate(objs):
            self.put(po + 24 * i, o)
        for i, c in enumerate(coords):
            self.put(pc + 16 * i, c)
        for i, g in enumerate(bgs):
            self.put(pb + 12 * i, g)
        return ptr

    def rom(self):
        return RomImage.from_bytes(bytes(self.buf))


def obj(local, x, y, script, flag=0):
    b = bytearray(24)
    b[0] = local
    struct.pack_into("<hh", b, 4, x, y)
    struct.pack_into("<IH", b, 16, a(script), flag)
    return bytes(b)


def bg(kind, x, y, union):
    return struct.pack("<hhBBH", x, y, 0, kind, 0) + union


def setvar2(item, qty):   # setorcopyvar 0x8000, item; setorcopyvar 0x8001, qty
    return b"\x1a\x00\x80" + struct.pack("<H", item) + b"\x1a\x01\x80" + struct.pack("<H", qty)


def ctx_for(b, maps, trainers=(), createmon=None, static_special=None, mechanics=None):
    rt = {"std_scripts": {"addr": a(STD)}, "items": {"addr": a(ITEMS), "stride": ISTRIDE, "count": 12}}
    if createmon:
        rt["createmon_native"] = {"addr": createmon}
    if static_special:
        rt["static_mon_special"] = {"addr": static_special}
    return SimpleNamespace(
        rom_id="x", rom=b.rom(), profile=SimpleNamespace(rom_tables=rt, mechanics=mechanics or {}), tables=FakeTables(),
        report=Report(),
        data={"maps": maps, "trainers": [dict(t, maps=["stale"]) for t in trainers]})


def mi(num=0, events=0, scripts=0, group=0):
    return MapInfo(group, num, 0, 5, "Route 1", a(events) if events else 0, a(scripts) if scripts else 0)


def of(ctx, kind):
    return [e for e in S.scan(ctx) if e["type"] == kind]


def test_scan_item_ball():
    b = B()
    b.put(0x300, setvar2(13, 1) + b"\x09\x01\x02")
    b.events(objs=[obj(3, 7, -2, 0x300, flag=0x3E8)])
    ev = of(ctx_for(b, [mi(events=EV)]), "item_ball")
    assert len(ev) == 1
    e = ev[0]
    assert (e["item"], e["item_name"], e["quantity"], e["flag"]) == (13, "Item13", 1, 0x3E8)
    assert (e["map"], e["map_name"], e["x"], e["y"], e["object_id"]) == ("0.0", "Route 1", 7, -2, 3)


def test_scan_gift_item_with_flag():
    b = B()
    # giveitem 11, 2; goto_if_eq-less path; setflag 0x20
    b.put(0x300, setvar2(11, 2) + b"\x09\x00" + b"\x29" + struct.pack("<H", 0x20) + b"\x02")
    b.events(objs=[obj(1, 4, 4, 0x300)])
    ev = of(ctx_for(b, [mi(events=EV)]), "gift_item")
    assert [(e["item"], e["quantity"], e["flag"]) for e in ev] == [(11, 2, 0x20)]
    # no flag after: key absent
    b.put(0x300, setvar2(11, 2) + b"\x09\x00\x02")
    ev = of(ctx_for(b, [mi(events=EV)]), "gift_item")
    assert "flag" not in ev[0]


def test_scan_tm_item_gets_move():
    b = B()
    for i in range(12):
        b.buf[ITEMS + i * ISTRIDE + 45] = 3 if i == 9 else 1
    struct.pack_into("<H", b.buf, ITEMS + 9 * ISTRIDE - 16, 337)
    b.put(0x300, setvar2(9, 1) + b"\x09\x00\x02")
    b.events(objs=[obj(1, 4, 4, 0x300)])
    ctx = ctx_for(b, [mi(events=EV)])
    e = of(ctx, "gift_item")[0]
    assert (e["tm_move"], e["tm_move_name"]) == (337, "Move337")
    assert tm_moves(ctx.rom, ctx.tables) == {9: 337} and is_tm(ctx.rom, ctx.tables, 9)
    assert not is_tm(ctx.rom, ctx.tables, 2)


def test_scan_hidden_item():
    b = B()
    b.events(bgs=[bg(7, 9, 8, struct.pack("<HH", 11, 5))])
    ev = of(ctx_for(b, [mi(events=EV)]), "hidden_item")
    assert len(ev) == 1
    assert (ev[0]["item"], ev[0]["item_name"], ev[0]["hidden_item_id"], ev[0]["flag"]) == \
        (11, "Item11", 5, S.FLAG_HIDDEN_ITEMS_START + 5)


@pytest.mark.parametrize("raw, item, hid", [
    (struct.pack("<I", 11 | 403 << 11 | 1 << 24), 11, 403),                 # 1.15: item:11, id:13, quantity:7, underfoot:1
    (struct.pack("<I", 11 | 0x1FFF << 11 | 127 << 24 | 1 << 31), 11, 0x1FFF),
    (struct.pack("<HH", 11, 255), 11, 255),                                 # before it: two u16
], ids=["packed", "packed-full", "two-u16"])
def test_scan_hidden_item_layouts(raw, item, hid):
    b = B()
    b.events(bgs=[bg(7, 9, 8, raw)])
    (e,) = of(ctx_for(b, [mi(events=EV)]), "hidden_item")
    assert (e["item"], e["item_name"], e["hidden_item_id"], e["flag"]) == \
        (item, f"Item{item}", hid, S.FLAG_HIDDEN_ITEMS_START + hid)


def test_a_field_move_obstacles_item_is_no_gift(monkeypatch):
    """A rock whose script hands out one of several items, one that has a single item, and an NPC's gift."""
    from pipeline.world import graph
    b = B()
    give = lambda i: setvar2(i, 1) + b"\x09\x00"      # noqa: E731
    b.put(0x300, give(4) + give(5) + b"\x02")
    b.put(0x340, give(6) + b"\x02")
    b.put(0x380, give(7) + b"\x29" + struct.pack("<H", 0x20) + b"\x02")
    b.events(objs=[obj(i + 1, i, 1, s) for i, s in enumerate((0x300, 0x340, 0x380))])
    ctx = ctx_for(b, [mi(events=EV)])
    ctx.profile.rom_tables["moves"] = {}
    monkeypatch.setattr(graph, "obstacle_script_map",
                        lambda rom, p, counts: ({s: "rock_smash" for s in counts if s != a(0x380)}, {}))
    evs = S.scan(ctx)
    assert [(e["item"], e["type"], e.get("obstacle"), e.get("choice")) for e in evs] == [
        (4, "obstacle_item", "rock_smash", True), (5, "obstacle_item", "rock_smash", True),
        (6, "obstacle_item", "rock_smash", None), (7, "gift_item", None, None)]
    from pipeline.rom.extract.items import build_sources
    src = build_sources(evs, {"areas": []})
    assert [src[i][0].get("one_of_several") for i in (4, 6, 7)] == [True, None, None]
    assert src[7][0]["type"] == "gift_item" and src[7][0]["flag"] == 0x20 and "obstacle" not in src[7][0]


def _hidden_code(add: bytes, get=0x200) -> RomImage:
    """lsls r0, #8; lsrs r0, #19 (the 13-bit id); ``add``; bl FlagGet at ``get``."""
    head = b"\x00\x02\xc0\x0c" + add
    off = get - (0x100 + len(head) + 4)
    bl = struct.pack("<HH", 0xF000 | off >> 12 & 0x7FF, 0xF800 | off >> 1 & 0x7FF)
    return RomImage.from_bytes(bytes(0x100) + head + bl + bytes(0x200))


@pytest.mark.parametrize("add, start", [(b"\xea\x30", 0xEA), (b"\xf5\x30\xff\x30", 0x1F4),            # adds #0xEA; #245, #255
                                        (b"\xfa\x21\x49\x00\x40\x18", 0x1F4),                      # movs r1; lsls r1, #1; adds r0, r1
                                        (b"\xea\x20", None)])                                      # the id is overwritten
def test_the_hidden_items_first_flag_is_what_the_code_adds_before_flagget(add, start):
    rom = _hidden_code(add)
    assert S.hidden_flags_start(rom, a(0x200)) == (start and (start, [a(0x102)]))
    assert S.hidden_flags_start(rom, a(0x210)) is None                             # another function is called


def test_scan_shop():
    b = B()
    b.put(0x400, struct.pack("<3HH", 4, 5, 6, 0))
    b.put(0x300, b"\x86" + struct.pack("<I", a(0x400)) + b"\x02")
    b.events(bgs=[bg(0, 1, 1, struct.pack("<I", a(0x300)))])
    ev = of(ctx_for(b, [mi(events=EV)]), "shop")
    assert [i["item"] for i in ev[0]["items"]] == [4, 5, 6]


def test_scan_badge():
    b = B()
    b.put(0x300, b"\x29" + struct.pack("<H", 0x867) + b"\x02")
    b.put(MS, b"\x03" + struct.pack("<I", a(0x300)) + b"\x00")
    ev = of(ctx_for(b, [mi(scripts=MS)]), "badge")
    assert [(e["badge"], e["flag"], e["source"]) for e in ev] == [(1, 0x867, "map_script")]


def test_scan_badge_and_starter_flags_come_from_the_profile():
    b = B()
    put_starters(b)
    # setflag 0xA02 (badge 5 here); setflag 0x900 (this profile's SYSTEM_FLAGS: the starter); special ChooseStarter
    b.put(0x300, b"\x29" + struct.pack("<H", 0xA02) + b"\x29" + struct.pack("<H", 0x900)
          + b"\x25" + struct.pack("<H", 0x9F) + b"\x02")
    b.put(MS, b"\x03" + struct.pack("<I", a(0x300)) + b"\x00")
    mech = {"badge_flags": [0x9FE + i for i in range(8)],
            "flag_bases": {"trainer_flags_start": 0x600, "system_flags": 0x900}}
    ev = S.scan(ctx_for(b, [mi(scripts=MS)], mechanics=mech))
    assert [(e["badge"], e["flag"]) for e in ev if e["type"] == "badge"] == [(5, 0xA02)]
    assert len([e for e in ev if e["type"] == "gift_mon"]) == 3
    assert [e for e in S.scan(ctx_for(b, [mi(scripts=MS)])) if e["type"] in ("badge", "gift_mon")] == []   # vanilla flags


def test_step_scripts_checks_the_badge_setters_and_says_where_the_flag_bases_come_from(monkeypatch):
    monkeypatch.setattr("pipeline.rom.extract.output.write_json", lambda *a, **k: None)
    b = B()
    b.put(0x300, b"\x29" + struct.pack("<H", 0x867) + b"\x02")         # badge 1 set by a script with no battle
    b.put(MS, b"\x03" + struct.pack("<I", a(0x300)) + b"\x00")
    ctx = ctx_for(b, [mi(scripts=MS)])
    S.step_scripts(ctx)
    checks = {c[0]: c for c in ctx.report.checks}
    assert not checks["flag bases from the profile"][1]
    assert not checks["each badge flag set by exactly one script, a trainer battle's"][1]


def test_scan_map_script_var_table():
    b = B()
    b.put(0x300, b"\x29" + struct.pack("<H", 0x86A) + b"\x02")
    b.put(0x500, struct.pack("<HHI", 0x4000, 1, a(0x300)) + struct.pack("<HHI", 0, 0, 0))
    b.put(MS, b"\x02" + struct.pack("<I", a(0x500)) + b"\x00")
    assert [e["badge"] for e in of(ctx_for(b, [mi(scripts=MS)]), "badge")] == [4]


def test_scan_gift_mon_through_createmon():
    b = B()
    flags = 1                                 # item present
    b.put(0x300, b"\x23" + struct.pack("<I", CREATEMON) + bytes([0, 6]) + struct.pack("<HHI", 25, 7, flags)
          + struct.pack("<H", 4) + b"\x02")
    b.events(objs=[obj(1, 2, 2, 0x300)])
    ev = of(ctx_for(b, [mi(events=EV)], createmon=CREATEMON), "gift_mon")
    assert [(e["species"], e["species_name"], e["level"], e["item"]) for e in ev] == [(25, "Mon25", 7, 4)]


def test_scan_object_gift_mon_carries_its_hide_flag():
    b = B()
    b.put(0x300, b"\x23" + struct.pack("<I", CREATEMON) + bytes([0, 6]) + struct.pack("<HHI", 155, 5, 0) + b"\x02")
    b.events(objs=[obj(4, 6, 8, 0x300, flag=0x2B), obj(5, 7, 8, 0x300)])
    ev = of(ctx_for(b, [mi(events=EV)], createmon=CREATEMON), "gift_mon")
    assert [(e["object_id"], e.get("flag")) for e in ev] == [(4, 0x2B)]      # one event per script command
    b.events(objs=[obj(5, 7, 8, 0x300)])
    assert "flag" not in of(ctx_for(b, [mi(events=EV)], createmon=CREATEMON), "gift_mon")[0]   # flag 0: always shown


STARTER_AT = 0x6000


def put_starters(b, species=(252, 255, 258)):
    # sPokeballCoords, pad, sStarterLabelCoords, pad, sStarterMon (1.9.3 starter_choose.c rodata)
    b.put(STARTER_AT, bytes([60, 64, 120, 88, 180, 64, 0, 0, 0, 9, 16, 10, 8, 4, 0, 0])
          + struct.pack("<3H", *species))


def test_find_starter_mon_by_shape():
    b = B()
    assert S.find_starter_mon(b.rom()) is None
    put_starters(b)
    t = S.find_starter_mon(b.rom())
    assert t["addr"] == a(STARTER_AT + 16) and t["species"] == [252, 255, 258]


def test_scan_starter_choice_where_the_first_pokemon_is_got():
    b = B()
    put_starters(b)
    # setflag FLAG_SYS_POKEMON_GET; special 0x9f (ChooseStarter); waitstate; end
    b.put(0x300, b"\x29" + struct.pack("<H", 0x860) + b"\x25" + struct.pack("<H", 0x9F) + b"\x27\x02")
    b.events(objs=[obj(2, 7, 14, 0x300)])
    ev = of(ctx_for(b, [mi(events=EV)]), "gift_mon")
    assert [(e["species"], e["level"], e["choice"], e["starter"]) for e in ev] == \
        [(252, 5, True, True), (255, 5, True, True), (258, 5, True, True)]
    b2 = B()
    b2.put(0x300, b"\x29" + struct.pack("<H", 0x860) + b"\x02")
    b2.events(objs=[obj(2, 7, 14, 0x300)])
    assert of(ctx_for(b2, [mi(events=EV)]), "gift_mon") == []        # no starter table found: nothing guessed


def test_scan_static_mon_setwildbattle():
    b = B()
    b.put(0x300, b"\xb6" + struct.pack("<HBHHBH", 150, 70, 0, 0, 0, 0) + b"\x02")
    b.events(objs=[obj(1, 2, 2, 0x300)])
    ev = of(ctx_for(b, [mi(events=EV)]), "static_mon")
    assert [(e["species"], e["level"]) for e in ev] == [(150, 70)]


def test_scan_static_mon_setwildbattle_carries_the_object_hide_flag():
    b = B()
    b.put(0x300, b"\xb6" + struct.pack("<HBHHBH", 150, 70, 0, 0, 0, 0) + b"\x02")
    b.events(objs=[obj(1, 2, 2, 0x300, flag=0x2B)])
    ev = of(ctx_for(b, [mi(events=EV)]), "static_mon")
    assert [(e["species"], e["flag"]) for e in ev] == [(150, 0x2B)]
    b.events(objs=[obj(1, 2, 2, 0x300)])                                 # flag 0: always shown, no key
    assert "flag" not in of(ctx_for(b, [mi(events=EV)]), "static_mon")[0]


def test_scan_static_mon_via_special_carries_the_object_hide_flag():
    b = B()
    b.put(0x300, static_script(150, 70) + b"\x02")
    b.events(objs=[obj(1, 2, 2, 0x300, flag=0x2B)])
    ev = of(ctx_for(b, [mi(events=EV)], static_special=0x1E1), "static_mon")
    assert [(e["species"], e["flag"]) for e in ev] == [(150, 0x2B)]


def test_scan_map_without_events():
    b = B()
    ctx = ctx_for(b, [mi(), mi(num=1, events=EV)])
    b.events()                                # zero counts
    ctx.rom = b.rom()
    assert S.scan(ctx) == []
    assert not ctx.report.undecoded_items


def test_scan_bad_pointer_reported_and_others_scanned():
    b = B()
    b.put(0x300, b"\x29" + struct.pack("<H", 0x867) + b"\x02")
    b.put(MS, b"\x03" + struct.pack("<I", a(0x300)) + b"\x00")
    bad = MapInfo(0, 0, 0, 5, "Bad", 0x0F000000, 0)       # events pointer past the ROM
    sc = S.Scanner(ctx_for(b, [bad, mi(num=1, scripts=MS)]))
    for m in sc.ctx.data["maps"]:
        sc.scan_map(m)
    assert sc.bad_ptrs and sc.bad_ptrs[0][0] == "0.0"
    assert [e["badge"] for e in sc.events] == [1]


def test_scan_unknown_opcode_aggregated():
    b = B()
    b.put(0x300, b"\xfe")
    b.events(objs=[obj(1, 2, 2, 0x300)])
    sc = S.Scanner(ctx_for(b, [mi(events=EV)]))
    sc.scan_map(sc.ctx.data["maps"][0])
    assert list(sc.unknown_ops) == [0xFE]


def test_scan_native_with_undecodable_tail_stops_path():
    b = B()
    nat = 0x08005001
    # callnative X; then gibberish that does not decode; a badge flag after it must not be emitted
    b.put(0x300, b"\x23" + struct.pack("<I", nat) + b"\x29" + struct.pack("<H", 0x867) + b"\xfe\xfe\xfe")
    b.events(objs=[obj(1, 2, 2, 0x300)])
    sc = S.Scanner(ctx_for(b, [mi(events=EV)]))
    sc.scan_map(sc.ctx.data["maps"][0])
    assert sc.events == [] and list(sc.suspect) == [nat]
    # same native followed by clean commands: events are kept
    b.put(0x300, b"\x23" + struct.pack("<I", nat) + b"\x29" + struct.pack("<H", 0x867) + b"\x02")
    sc = S.Scanner(ctx_for(b, [mi(events=EV)]))
    sc.scan_map(sc.ctx.data["maps"][0])
    assert [e["badge"] for e in sc.events] == [1] and not sc.suspect


def test_scan_unresolved_var_reported_with_id():
    b = B()
    b.put(0x300, b"\x23" + struct.pack("<I", CREATEMON) + bytes([0, 6]) + struct.pack("<HHI", 0x800D, 7, 0) + b"\x02")
    b.events(objs=[obj(1, 2, 2, 0x300)])
    sc = S.Scanner(ctx_for(b, [mi(events=EV)], createmon=CREATEMON))
    sc.scan_map(sc.ctx.data["maps"][0])
    assert sc.events == []
    assert [(m, r.split(":")[0]) for m, _a, r in sc.unresolved] == \
        [("0.0", "createmon species/level from unresolved var 0x800d")]


def sv(var, val):
    return b"\x16" + struct.pack("<HH", var, val)


def static_script(species, level, item=0, special=0x1E1):
    return sv(0x8004, species) + sv(0x8005, level) + sv(0x8006, item) + b"\x25" + struct.pack("<H", special)


def test_find_static_mon_special_by_shape():
    b = B()
    off = 0x300
    for sp in (144, 145, 146, 150, 151, 243):                   # 6 distinct species, levels 1..100
        b.put(off, static_script(sp, 50))
        off += 0x20
    for i in range(6):                                          # another special: always species 2
        b.put(off, static_script(2, 1, 0, 0x0EA))
        off += 0x20
    t = S.find_static_mon_special(b.rom())
    assert t["addr"] == 0x1E1
    b2 = B()
    for i in range(6):
        b2.put(0x300 + 0x20 * i, static_script(2, 1, 0, 0x0EA))
    assert S.find_static_mon_special(b2.rom()) is None


def test_scan_static_mon_via_special_with_item():
    b = B()
    b.put(0x300, static_script(150, 70, 4) + b"\x02")
    b.events(objs=[obj(1, 2, 2, 0x300)])
    ev = of(ctx_for(b, [mi(events=EV)], static_special=0x1E1), "static_mon")
    assert [(e["species"], e["species_name"], e["level"], e["item"]) for e in ev] == [(150, "Mon150", 70, 4)]
    assert "choice" not in ev[0]


def test_scan_random_gift_item_emits_each_choice():
    b = B()
    # random 3; addvar VAR_RESULT, 5; giveitem VAR_RESULT -> items 5, 6, 7
    rnd = [op for op, v in S.load_cmds().items() if v["name"] == "random"][0]
    add = [op for op, v in S.load_cmds().items() if v["name"] == "addvar"][0]
    b.put(0x300, bytes([rnd]) + struct.pack("<H", 3) + bytes([add]) + struct.pack("<HH", 0x800D, 5)
          + setvar2(0x800D, 1) + b"\x09\x00\x02")
    b.events(objs=[obj(1, 4, 4, 0x300)])
    ev = of(ctx_for(b, [mi(events=EV)]), "gift_item")
    assert sorted(e["item"] for e in ev) == [5, 6, 7] and all(e["choice"] for e in ev)


def test_scan_var_set_on_several_paths_is_unresolved():
    b = B()
    # compare VAR_RESULT,1; goto_if ne -> L (skipping the setter); setorcopyvar VAR_RESULT, 9; L: giveitem VAR_RESULT
    cmp_op = [op for op, v in S.load_cmds().items() if v["name"] == "compare_var_to_value"][0]
    gif = [op for op, v in S.load_cmds().items() if v["name"] == "goto_if"][0]
    setv = b"\x1a" + struct.pack("<HH", 0x800D, 9)
    pre = bytes([cmp_op]) + struct.pack("<HH", 0x800D, 1) + bytes([gif, 5]) + struct.pack("<I", a(0x300 + 5 + 6 + len(setv)))
    b.put(0x300, pre + setv + setvar2(0x800D, 1) + b"\x09\x00\x02")
    b.events(objs=[obj(1, 4, 4, 0x300)])
    sc = S.Scanner(ctx_for(b, [mi(events=EV)]))
    sc.scan_map(sc.ctx.data["maps"][0])
    assert sc.events == [] and "0x800d" in sc.unresolved[0][2]


def _dispatcher_script(base):
    """special; waitstate; special; then >= 8 compare VAR_RESULT / goto_if pairs, each giving an item."""
    cmp_op = [op for op, v in S.load_cmds().items() if v["name"] == "compare_var_to_value"][0]
    gif = [op for op, v in S.load_cmds().items() if v["name"] == "goto_if"][0]
    ws = [op for op, v in S.load_cmds().items() if v["name"] == "waitstate"][0]
    body = b"\x25" + struct.pack("<H", 0x228) + bytes([ws]) + b"\x25" + struct.pack("<H", 0x229)
    branches = []
    off = base + len(body) + 8 * 11 + 1
    for k in range(8):
        body += bytes([cmp_op]) + struct.pack("<HH", 0x800D, k) + bytes([gif, 1]) + struct.pack("<I", a(off))
        branches.append(setvar2(k + 1, 1) + b"\x09\x00\x02")
        off += len(branches[-1])
    return body + b"\x02" + b"".join(branches)


def test_code_entry_dispatcher_gifts_are_tagged_forbidden():
    b = B()
    script = _dispatcher_script(0x300)
    b.put(0x300, script)
    b.put(0x900, setvar2(3, 1) + b"\x09\x00\x02")                   # a plain gift elsewhere
    b.events(objs=[obj(1, 4, 4, 0x300), obj(2, 5, 5, 0x900)])
    ev = of(ctx_for(b, [mi(events=EV)]), "gift_item")
    tagged = [e for e in ev if e.get("forbidden")]
    assert len(tagged) == 8 and {e["forbidden"] for e in tagged} == {"cheat_code"}
    plain = [e for e in ev if not e.get("forbidden")]
    assert [e["object_id"] for e in plain] == [2]


def test_trainer_maps_many_and_none():
    b = B()
    tb = b"\x5c\x00" + struct.pack("<HH", 2, 0) + struct.pack("<II", 0, 0) + b"\x02"   # type 0 trainer 2
    b.put(0x300, tb)
    tb2 = b"\x5c\x00" + struct.pack("<HH", 2, 0) + struct.pack("<II", 0, 0) + b"\x02"
    b.put(0x340, tb2)
    b.events(objs=[obj(1, 2, 2, 0x300)])
    b.events(objs=[obj(1, 2, 2, 0x340)], ptr=EV + 0x800)
    trainers = [{"id": i, "name": f"T{i}"} for i in range(4)]
    ctx = ctx_for(b, [mi(events=EV), mi(num=1, events=EV + 0x800)], trainers)
    ev = S.scan(ctx)
    assert [(e["trainer"], e["trainer_name"], e["map"]) for e in ev] == [(2, "T2", "0.0"), (2, "T2", "0.1")]
    by = {t["id"]: t["maps"] for t in ctx.data["trainers"]}
    assert by == {0: [], 1: [], 2: ["0.0", "0.1"], 3: []}


@needs_rom
def test_seaglass_scan():
    import json
    from pipeline.rom.profile import load_profile
    from pipeline.rom.extract import ExtractCtx
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.extract.trainers import run_trainers_step
    from pipeline.rom.tables import RomTables

    profile = load_profile(SEAGLASS)
    rt = profile.rom_tables
    if not {"std_scripts", "createmon_native", "object_item_native", "static_mon_special"} <= set(rt):
        pytest.skip("run `nuz extract` to register the script anchors")
    rom = RomImage(ROM_FILE)
    ctx = ExtractCtx(SEAGLASS, rom, profile, RomTables(rom, profile), Report())
    ctx.data["maps"] = list_maps(rom, profile)
    trainers = json.loads((rom_dir(SEAGLASS) / "extracted" / "trainers.json").read_text())
    ctx.data["trainers"] = trainers
    ev = S.scan(ctx)
    roxanne = next(t for t in trainers if t["name"].lower() == "roxanne")
    assert roxanne["maps"], "Roxanne's battle is on some map"
    badge1 = [e for e in ev if e["type"] == "badge" and e["badge"] == 1]
    assert badge1 and badge1[0]["map"] == roxanne["maps"][0]
    assert {e["badge"] for e in ev if e["type"] == "badge"} == set(range(1, 9))
    balls = [e for e in ev if e["type"] == "item_ball" and e["map_name"] in ("Route 102", "Route 104")]
    assert balls and any(e["item_name"] == "Potion" and e["flag"] == 0x3E8 for e in balls)
    gifts = [e for e in ev if e["type"] == "gift_item"]
    assert any(e["map_name"] == "Petalburg City" and e["item_name"] == "Exp. Share" for e in gifts)
    assert any(e["map_name"] in ("Route 104", "Petalburg Woods") for e in gifts)
    shops = [e for e in ev if e["type"] == "shop"]
    assert shops and all(e["items"] for e in shops)
    assert any("tm_move" in e for e in ev)
    statics = {e["species_name"] for e in ev if e["type"] == "static_mon"}
    for legend in ("Articuno", "Zapdos", "Moltres", "Mewtwo", "Mew", "Raikou", "Entei", "Suicune",
                   "Lugia", "Ho-Oh", "Celebi", "Latias", "Latios", "Jirachi", "Deoxys",
                   "Regirock", "Rayquaza", "Kyogre", "Groudon"):
        assert legend in statics, legend
    forb = [e for e in ev if e.get("forbidden")]
    assert forb and {e["forbidden"] for e in forb} == {"cheat_code"}
    assert {e["map_name"] for e in forb} == {"Littleroot Town"}
    free = {e["species_name"] for e in ev if e["type"] == "gift_mon" and not e.get("forbidden")}
    assert {"Castform", "Pichu", "Beldum", "Anorith", "Lileep"} <= free
    starters = [e for e in ev if e.get("starter")]
    assert {(e["map_name"], e["species_name"]) for e in starters} == \
        {("Route 101", "Treecko"), ("Route 101", "Torchic"), ("Route 101", "Mudkip")}
    johto = [e for e in ev if e["type"] == "gift_mon" and e["species_name"] in ("Cyndaquil", "Totodile", "Chikorita")
             and not e.get("forbidden")]
    assert len(johto) == 3 and all(e.get("flag") for e in johto)      # hidden lab balls (post-game in 1.9.3)


def _shop_script(b, at, gated):
    """pokemart at 0x400 reached from object script ``at``: after `checkflag 0x110; goto_if eq` (gated) or directly."""
    ops = S.load_cmds()
    op = {v["name"]: k for k, v in ops.items()}
    b.put(0x500, struct.pack("<3HH", 4, 5, 6, 0))
    b.put(0x400, bytes([op["pokemart"]]) + struct.pack("<I", a(0x500)) + b"\x02")
    if gated:
        b.put(at, bytes([op["checkflag"]]) + struct.pack("<H", 0x110) + bytes([op["goto_if"], 1])
              + struct.pack("<I", a(0x400)) + b"\x02")     # flag clear: ends with no shop
    else:
        b.put(at, bytes([op["goto"]]) + struct.pack("<I", a(0x400)))


def test_scan_shop_behind_a_flag_check_carries_when():
    b = B()
    _shop_script(b, 0x300, gated=True)
    b.events(objs=[obj(2, 4, 4, 0x300)])
    (e,) = of(ctx_for(b, [mi(events=EV)]), "shop")
    assert e["when"] == [[{"flag": 0x110, "set": True}]] and e["source"] == "object"


def test_scan_shop_every_path_reaches_has_no_when():
    b = B()
    _shop_script(b, 0x300, gated=False)
    b.events(objs=[obj(2, 4, 4, 0x300)])
    (e,) = of(ctx_for(b, [mi(events=EV)]), "shop")
    assert "when" not in e


def test_scan_shop_with_an_unchecked_path_has_no_when():
    b = B()
    op = {v["name"]: k for k, v in S.load_cmds().items()}
    _shop_script(b, 0x300, gated=True)
    # no flag check before either jump: both paths reach the pokemart unconditioned
    b.put(0x300, bytes([op["goto_if"], 1]) + struct.pack("<I", a(0x400)) + bytes([op["goto"]]) + struct.pack("<I", a(0x400)))
    b.events(objs=[obj(2, 4, 4, 0x300)])
    (e,) = of(ctx_for(b, [mi(events=EV)]), "shop")
    assert "when" not in e                                            # a free path is never turned into a gate


# -- `pokemart NULL`: the stock is one of nine lists, picked in code by the number of badges ---------------------------
STOCK = [list(range(1, n + 3)) for n in range(S.MART_LEVELS)]               # [1, 2] .. [1..10]
STOCK_B = [[1, 11, *range(3, n + 3)] for n in range(S.MART_LEVELS)]         # never sells 2; only this one sells 11
BADGES = [300 + i for i in range(8)]


def put_stock(b, table, lists):
    """A pointer table at `table`, its lists after it."""
    at = table + 4 * len(lists) + 4
    for i, ids in enumerate(lists):
        b.put(table + 4 * i, struct.pack("<I", a(at)))
        b.put(at, struct.pack(f"<{len(ids) + 1}H", *ids, 0))
        at += 2 * len(ids) + 2


def mart_ctx(*tables, ptr=0, gated=False):
    """A clerk (object 2 of map 0.0) whose script runs `pokemart ptr`, in a ROM with these stock tables."""
    b = B()
    _shop_script(b, 0x300, gated)
    b.put(0x401, struct.pack("<I", ptr))
    b.events(objs=[obj(2, 4, 4, 0x300)])
    for i, lists in enumerate(tables):
        put_stock(b, 0x3000 + 0x800 * i, lists)
    ctx = ctx_for(b, [mi(events=EV)], mechanics={
        "badge_flags": BADGES, "flag_bases": {"trainer_flags_start": 0x600, "system_flags": 0x900}})
    ctx.tables.item = lambda i: SimpleNamespace(name=f"Item{i}", price=0 if i == 0 else 100)
    return ctx


def stock_at(events, *badges):
    """The item ids of the one shop event open with these badges held and flag 0x110 set."""
    from pipeline.exec.mart import _shut_now
    s = SimpleNamespace(badges=list(badges), flags=bytes(64), flag=lambda f: f == 0x110)
    (e,) = [e for e in events if not _shut_now(e, s)]
    return [i["item"] for i in e["items"]]


@pytest.mark.parametrize("gated", (False, True))
def test_a_null_mart_has_one_stock_per_badge_count_with_the_items_every_table_sells(gated):
    one, two = (of(mart_ctx(*t, gated=gated), "shop") for t in ((STOCK,), (STOCK, STOCK_B)))
    assert len(one) == len(two) == 9
    for n in range(9):
        assert stock_at(one, *range(1, n + 1)) == STOCK[n]
        assert stock_at(two, *range(1, n + 1)) == [1, *range(3, n + 3)]        # not 2 or 11: the setting is not read
    assert all(e.get("when") == ([[GATED]] if gated else None) for e in one)


GATED = {"flag": 0x110, "set": True}


def test_a_null_mart_counts_badges_taken_out_of_order():
    one = of(mart_ctx(STOCK), "shop")
    assert stock_at(one, 1, 2, 3, 4, 6) == STOCK[5]                 # H&S: Chuck, Jasmine, Pryce in any order
    assert stock_at(one, *range(1, 17)) == STOCK[8]                 # H&S has 16 badges: the game stops counting at 8


NOT_STOCK = {
    "eight": STOCK[:8], "never grows": [STOCK[3]] * 9, "loses an item": [*STOCK[:4], [1, 3, 4, 5, 6, 7], *STOCK[5:]],
    "shrinks": STOCK[::-1], "an id with no price": [[*ids, 12] for ids in STOCK], "an item twice": [[*ids, 1] for ids in STOCK],
    "an empty list": [[], *STOCK[1:]]}


@pytest.mark.parametrize("lists", NOT_STOCK.values(), ids=NOT_STOCK)
def test_no_stock_is_claimed_without_a_badge_count_table(lists):
    ctx = mart_ctx(lists)
    sc = S.Scanner(ctx)
    sc.scan_map(ctx.data["maps"][0])
    assert S.find_badge_marts(ctx.rom, set(range(1, 12))) == []
    assert [e["items"] for e in sc.events if e["type"] == "shop"] in ([], [[]]) and len(sc.bad_ptrs) == 1


def test_no_stock_table_through_a_word_that_is_no_pointer_or_a_list_with_no_end():
    for off, word in ((0x3000 + 16, 7), (0x3000 + 16, 0x0F000000), (0x3000 + 16, a(0x3101))):
        b = B()
        put_stock(b, 0x3000, STOCK)
        b.put(off, struct.pack("<I", word))
        assert S.find_badge_marts(b.rom(), set(range(1, 12))) == []


def test_a_pointer_before_the_table_does_not_shift_the_badge_counts():
    b = B()
    put_stock(b, 0x3000, [[1, 2], *STOCK])
    assert S.find_badge_marts(b.rom(), set(range(1, 12))) == []     # nothing says where the table starts
    b.put(0x2000, struct.pack("<I", a(0x3004)))                     # code points to it
    assert S.find_badge_marts(b.rom(), set(range(1, 12))) == [(a(0x3004), STOCK)]
    b.put(0x2004, struct.pack("<I", a(0x3000)))                     # and to the one before: not settled
    assert S.find_badge_marts(b.rom(), set(range(1, 12))) == []


@pytest.mark.parametrize("ptr", (0x0F000000, 0x00000004))
def test_a_wrong_pokemart_pointer_that_is_not_null_is_reported(ptr):
    ctx = mart_ctx(STOCK, ptr=ptr)
    sc = S.Scanner(ctx)
    sc.scan_map(ctx.data["maps"][0])
    assert not [e for e in sc.events if e["type"] == "shop"]
    (bad,) = sc.bad_ptrs
    assert "pokemart item list" in str(bad) and "NULL" not in str(bad)


@pytest.mark.parametrize("rom_id, tables", [("emerald-us-f3ae0881", 0), (SEAGLASS, 0), ("pokemon-hns-79ee6df0", 2)])
def test_badge_count_tables_in_the_real_roms(rom_id, tables):
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    files = sorted((rom_dir(rom_id) / "rom").glob("*.gba"))
    if not files:
        pytest.skip(f"{rom_id} ROM not present")
    rom, p = RomImage(files[0]), load_profile(rom_id)
    t = RomTables(rom, p)
    got = S.find_badge_marts(rom, {i for i in range(1, p.rom_tables["items"]["count"]) if t.item(i).price})
    assert len(got) == tables
    if tables:      # hns src/shop.c sShopInventories, then sShopInventories_PC (a challenge setting picks it)
        first, pc = ([t.item(i).name for i in lists[0]] for _, lists in got)
        assert first == ["Poké Ball", "Potion", "Antidote", "Burn Heal", "Ice Heal", "Awakening", "Paralyze Heal",
                         "Repel", "Escape Rope"] and pc == [*first[:2], "Ether", *first[2:]]
        assert [len(ids) for ids in got[0][1]] == [9, 11, 12, 13, 13, 16, 17, 19, 20]


# -- the trainer flag base proven from the ROM's code (1.15.2 engines) ------------------------------------------------
FLAG_GET, BADGE = 0x1000, 0x880
HNS = "pokemon-hns-79ee6df0"
HNS_ROMS = sorted((rom_dir(HNS) / "rom").glob("*.gba"))


def _bl(at, to):
    off = to - (at + 4)
    return struct.pack("<HH", 0xF000 | off >> 12 & 0x7FF, 0xF800 | off >> 1 & 0x7FF)


def _flag_rom(monkeypatch, base_imm=0xA0, at=0x2000, call=FLAG_GET, unlocks=(FLAG_GET,)):
    """A ROM whose unlock functions call `unlocks` with a badge flag and whose code at `at` is HasTrainerBeenFought's:
    movs r1, #base_imm; lsls r1, #3; mov ip, r1; add r0, ip; the u16 cast; bl `call`."""
    b = B()
    funcs = []
    for i, get in enumerate(unlocks):
        f = 0x1100 + 0x20 * i
        b.put(f, struct.pack("<HH", 0x2088, 0x0100) + _bl(f + 4, get) + b"\x70\x47")    # r0 = 0x88 << 4
        funcs.append((a(f) | 1, 15))
    b.put(at, struct.pack("<6H", 0x2100 | base_imm, 0x00C9, 0x468C, 0x4460, 0x0400, 0x0C00) + _bl(at + 12, call))
    monkeypatch.setattr("pipeline.rom.field_moves.field_move_table", lambda rom, tables: (0, tuple(funcs), ""))
    return b


def test_prove_trainer_flags_wants_the_base_added_before_flagget(monkeypatch):
    got = S.prove_trainer_flags(_flag_rom(monkeypatch).rom(), None, 0x500, [BADGE])
    assert "trainer_flags_start 0x500" in got and f"{a(FLAG_GET):#010x}" in got and got.endswith(f"{a(0x2000):#010x}")


@pytest.mark.parametrize("kw", [{"base_imm": 0xA1},                              # another base
                                {"at": 0x2001},                                  # not on a halfword
                                {"call": FLAG_GET + 0x40},                       # the bl is not FlagGet
                                {"unlocks": ()},                                 # no FlagGet found
                                {"unlocks": (FLAG_GET, FLAG_GET + 0x40)}])       # two candidates
def test_prove_trainer_flags_proves_nothing_else(monkeypatch, kw):
    assert S.prove_trainer_flags(_flag_rom(monkeypatch, **kw).rom(), None, 0x500, [BADGE]) is None


def _flag_step(monkeypatch, mechanics, **kw):
    monkeypatch.setattr("pipeline.rom.extract.output.write_json", lambda *a, **k: None)
    monkeypatch.setattr(S, "_layout_mechanics", lambda p: {
        "trainer_flags_start": 0x500, "system_flags": 0x890, "badge01_flag": BADGE, "num_badges": 8})
    ctx = ctx_for(_flag_rom(monkeypatch, **kw), [mi()], mechanics=mechanics)
    S.step_scripts(ctx)
    return ctx


def test_step_scripts_records_the_engine_flag_bases_only_when_proven(monkeypatch):
    ctx = _flag_step(monkeypatch, {"engine": "e"})
    fb = ctx.profile.mechanics["flag_bases"]
    assert (fb["trainer_flags_start"], fb["system_flags"]) == (0x500, 0x890)
    assert "before FlagGet" in fb["evidence"][0] and len(fb["evidence"]) == 2
    ctx = _flag_step(monkeypatch, {"engine": "e"}, base_imm=0xA1)
    assert "flag_bases" not in ctx.profile.mechanics
    assert any("not recorded" in n for n in ctx.report.notes)


def test_step_scripts_leaves_flag_bases_the_profile_has(monkeypatch):
    monkeypatch.setattr(S, "prove_trainer_flags", lambda *a: pytest.fail("nothing to prove"))
    own = {"trainer_flags_start": 0x600, "system_flags": 0x900}
    assert _flag_step(monkeypatch, {"flag_bases": dict(own)}).profile.mechanics["flag_bases"] == own


@pytest.mark.skipif(not HNS_ROMS, reason="Heart & Soul ROM not present")
def test_the_hns_profile_flag_base_is_the_one_its_code_proves():
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    prof, rom = load_profile(HNS), RomImage(HNS_ROMS[0])
    fb = prof.mechanics["flag_bases"]
    proof = S.prove_trainer_flags(rom, RomTables(rom, prof), fb["trainer_flags_start"], S.badge_flags(prof))
    assert proof == fb["evidence"][0]
    assert S.prove_trainer_flags(rom, RomTables(rom, prof), 0x860, S.badge_flags(prof)) is None
