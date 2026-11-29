from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract.battle_facts import (ANCHORS, MOVE_FIELD_ANCHORS, find_move_fields, find_move_target_bits,
                                               step_battle_facts)
from pipeline.rom.extract.output import AnchorCheckFailed, Report

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
FIELDS = ("power", "type", "category", "pp", "priority")


class FakeTables:
    def __init__(self, targets: dict[str, int], fields: dict | None = None):
        fields = fields or {}
        names = list(dict.fromkeys([*targets, *fields]))
        self._ids = {n.lower(): i for i, n in enumerate(names, 1)}
        self._m = {i: SimpleNamespace(target=targets.get(n), **dict(zip(FIELDS, fields.get(n, (None,) * 5))))
                   for n, i in zip(names, self._ids.values())}

    def move_id(self, name):
        return self._ids.get(name.lower())

    def move(self, i):
        return self._m[i]


def test_anchors_match():
    out = find_move_target_bits(FakeTables(dict(ANCHORS)))
    assert out["kind"] == "expansion"
    assert out["checked"]["Haze"] == 272


def test_mismatch_unknown():
    out = find_move_target_bits(FakeTables(ANCHORS | {"Earthquake": 8}))
    assert out["kind"] == "unknown"
    assert any("Earthquake" in e for e in out["evidence"] if e.startswith("mismatch"))


def test_too_few_anchors_unknown():
    out = find_move_target_bits(FakeTables({n: ANCHORS[n] for n in list(ANCHORS)[:5]}))
    assert out["kind"] == "unknown"


@pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
def test_seaglass_move_targets_rom():
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage

    out = find_move_target_bits(RomTables(RomImage(ROM_FILE), load_profile(SEAGLASS)))
    assert out["kind"] == "expansion", out["evidence"]


def test_move_fields_seaglass_values_verified():
    assert find_move_fields(FakeTables({}, dict(MOVE_FIELD_ANCHORS)))["kind"] == "verified"


def test_move_fields_two_rebalanced_still_verified():
    out = find_move_fields(FakeTables({}, MOVE_FIELD_ANCHORS | {"Pound": (50, 1, 0, 35, 0),
                                                                 "Surf": (95, 12, 1, 15, 0)}))
    assert out["kind"] == "verified"
    assert any(e.startswith("Pound") for e in out["evidence"])


def _ctx(tables, monkeypatch):
    import pipeline.rom.profile as prof
    monkeypatch.setattr(prof, "save_profile", lambda p: None)
    return SimpleNamespace(tables=tables, profile=SimpleNamespace(mechanics={}), report=Report())


def test_garbage_move_offsets_fail_the_step(monkeypatch):
    garbage = {n: (v[0] * 3 % 512, (v[1] + 4) % 21, 3, 0, 7) for n, v in MOVE_FIELD_ANCHORS.items()}
    ctx = _ctx(FakeTables(dict(ANCHORS), garbage), monkeypatch)
    with pytest.raises(AnchorCheckFailed):
        step_battle_facts(ctx)
    assert ctx.profile.mechanics["move_fields"]["kind"] == "unknown"


def test_move_target_mismatch_fails_the_step(monkeypatch):
    ctx = _ctx(FakeTables(ANCHORS | {"Earthquake": 8}, dict(MOVE_FIELD_ANCHORS)), monkeypatch)
    with pytest.raises(AnchorCheckFailed):
        step_battle_facts(ctx)
    assert ctx.profile.mechanics["move_fields"]["kind"] == "verified"


def test_step_passes_on_seaglass_values(monkeypatch):
    ctx = _ctx(FakeTables(dict(ANCHORS), dict(MOVE_FIELD_ANCHORS)), monkeypatch)
    step_battle_facts(ctx)
    assert ctx.profile.mechanics["move_fields"]["kind"] == "verified"
    assert all(ok for _, ok, _ in ctx.report.checks)


@pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
def test_seaglass_move_fields_rom():
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage

    out = find_move_fields(RomTables(RomImage(ROM_FILE), load_profile(SEAGLASS)))
    assert out["kind"] == "verified" and len(out["checked"]) == len(MOVE_FIELD_ANCHORS), out["evidence"]


# The Exp. Candy table: field-use function -> the callback it stores -> the one table its literal pools point at --------
def _candy_rom(tables=(0x800,), plain=()):
    """Field function at 0x100 (`ldr r3,=cb_var; ldr r2,=callback|1; str r2,[r3]; bx lr`), callback at 0x200: per
    table in ``tables`` a block `ldr r2,=table; sub r3,#1; lsl r3,r3,#2; ldr r1,[r3,r2]` (read by hold_param), per
    table in ``plain`` a block that loads it and reads it another way. 0x800 holds 5 increasing values, 0x900 another 5."""
    import struct

    from pipeline.world.rom_image import RomImage
    data = bytearray(0x1000)
    struct.pack_into("<4H2I", data, 0x100, 0x4B01, 0x4A02, 0x601A, 0x4770, 0x03005248, 0x08000201)
    blocks = [(t, (0x3B01, 0x009B, 0x5899)) for t in tables] + [(t, (0x6811, 0x3301, 0x46C0)) for t in plain]
    for i, (t, ops) in enumerate(blocks):
        a, lit = 0x200 + 8 * i, 0x280 + 4 * i
        struct.pack_into("<4H", data, a, 0x4A00 | (lit - ((a + 4) & ~3)) // 4, *ops)
        struct.pack_into("<I", data, lit, 0x08000000 + t)
    struct.pack_into("<5I", data, 0x800, 100, 800, 3000, 10000, 30000)
    struct.pack_into("<5I", data, 0x900, 1, 2, 3, 4, 5)
    return RomImage.from_bytes(bytes(data))


CANDY_ITEMS = [{"name": "Rare Candy", "effect": {"level_up": True}, "hold_param": 0, "field_use_func": "0x08000101"},
               *({"name": f"Exp. Candy {s}", "effect": {}, "hold_param": i + 1, "field_use_func": "0x08000101"}
                 for i, s in enumerate(("XS", "S", "M", "L", "XL")))]


def test_exp_candy_table_found_through_the_field_function():
    from pipeline.rom.extract.battle_facts import find_exp_candy_table
    out = find_exp_candy_table(_candy_rom(), CANDY_ITEMS)
    assert out["addr"] == 0x08000800 and out["values"] == [100, 800, 3000, 10000, 30000]
    assert any("0x08000201" in e for e in out["evidence"])
    assert find_exp_candy_table(_candy_rom(plain=(0x900,)), CANDY_ITEMS)["addr"] == 0x08000800   # the decoy is not read


def test_exp_candy_table_refused_when_not_unique_or_missing():
    from pipeline.rom.extract.battle_facts import find_exp_candy_table
    assert find_exp_candy_table(_candy_rom(tables=(0x800, 0x900)), CANDY_ITEMS) is None
    assert find_exp_candy_table(_candy_rom(tables=()), CANDY_ITEMS) is None
    assert find_exp_candy_table(_candy_rom(tables=(), plain=(0x800,)), CANDY_ITEMS) is None   # loaded, not indexed
    assert find_exp_candy_table(_candy_rom(), CANDY_ITEMS[:1]) is None          # no Exp. Candy in the item records


@pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
def test_seaglass_exp_candy_table_rom():
    import json

    from pipeline.rom.extract.battle_facts import find_exp_candy_table
    from pipeline.world.rom_image import RomImage

    items = json.loads((rom_dir(SEAGLASS) / "extracted" / "items.json").read_text()).values()
    out = find_exp_candy_table(RomImage(ROM_FILE), items)
    assert out and out["addr"] == 0x0893E718 and out["values"] == [100, 800, 3000, 10000, 30000], out


def test_record_exp_candy_writes_the_table_and_keeps_a_measured_one():
    from pipeline.rom.extract.battle_facts import record_exp_candy
    mech = {}
    assert record_exp_candy(mech, _candy_rom(), CANDY_ITEMS)["values"] == [100, 800, 3000, 10000, 30000]
    mech = {}
    assert record_exp_candy(mech, _candy_rom(), [])["values"] is None and mech["exp_candy"]["evidence"]
    measured = {"values": [1, 2, 3, 4, 5], "evidence": ["measured"]}
    mech = {"exp_candy": measured}
    assert record_exp_candy(mech, _candy_rom(tables=()), CANDY_ITEMS) is measured and mech["exp_candy"] is measured
