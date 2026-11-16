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


def ctx_for(b, maps, trainers=(), createmon=None):
    rt = {"std_scripts": {"addr": a(STD)}, "items": {"addr": a(ITEMS), "stride": ISTRIDE, "count": 12}}
    if createmon:
        rt["createmon_native"] = {"addr": createmon}
    return SimpleNamespace(
        rom_id="x", rom=b.rom(), profile=SimpleNamespace(rom_tables=rt), tables=FakeTables(),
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
    struct.pack_into("<H", b.buf, ITEMS + 9 * ISTRIDE + 68, 337)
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


def test_scan_static_mon_setwildbattle():
    b = B()
    b.put(0x300, b"\xb6" + struct.pack("<HBHHBH", 150, 70, 0, 0, 0, 0) + b"\x02")
    b.events(objs=[obj(1, 2, 2, 0x300)])
    ev = of(ctx_for(b, [mi(events=EV)]), "static_mon")
    assert [(e["species"], e["level"]) for e in ev] == [(150, 70)]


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
    assert sc.events == [] and list(sc.unresolved) == ["createmon species/level through unresolved var 0x800d"]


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
    if not {"std_scripts", "createmon_native", "object_item_native"} <= set(rt):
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
