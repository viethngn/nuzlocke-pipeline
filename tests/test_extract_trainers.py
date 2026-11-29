import struct
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.charmap import encode_text
from pipeline.rom.extract import ExtractCtx
from pipeline.rom.extract import trainers as T
from pipeline.rom.extract.output import Report
from pipeline.rom.profile import Profile
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")

TBL, CLS, STRIDE = 0x1000, 0x1800, 16


def a(off):
    return ROM_BASE + off


class FakeTables:
    names = {25: "Pikachu", 4: "Charmander"}
    abilities = {25: (9, 0, 31), 4: (66, 94, 0)}       # slot 2 is the hidden ability
    learn = {4: [(1, 10), (1, 52), (4, 33), (7, 40), (9, 99)]}

    def species(self, i):
        return SimpleNamespace(name=self.names[i], abilities=self.abilities[i])

    def move(self, i):
        return SimpleNamespace(name=f"Move{i}")

    def item(self, i):
        return SimpleNamespace(name=f"Item{i}")

    def ability(self, i):
        return SimpleNamespace(name=f"Ability{i}")

    def learnset(self, i):
        return self.learn.get(i, [])


def entry(buf, i, name, cls, party_off, size, items=(), ai=7, flags=0):
    o = TBL + i * 36
    struct.pack_into("<II", buf, o, ai, a(party_off) if party_off else 0)
    struct.pack_into("<4H", buf, o + 8, *(list(items) + [0] * 4)[:4])
    buf[o + T.T_CLASS] = cls
    n = encode_text(name)
    buf[o + T.T_NAME:o + T.T_NAME + len(n)] = n
    buf[o + T.T_FLAGS] = flags
    buf[o + T.T_PARTY_SIZE] = size


def mon(buf, off, species, level, moves=(), item=0, ability=0, iv=0):
    struct.pack_into("<III", buf, off, 0, 0, iv)
    struct.pack_into("<4H", buf, off + 12, *(list(moves) + [0] * 4)[:4])
    struct.pack_into("<HHH", buf, off + 20, species, item, ability)
    buf[off + 26] = level


def build_bytes(party_ptr_ok=True) -> bytearray:
    buf = bytearray(0x8000)
    entry(buf, 1, "ROXANNE", 2, 0x2000 if party_ptr_ok else 0x7FF0, 2, items=(13,), flags=1)
    entry(buf, 2, "BRAWLY", 2, 0x2100, 1)
    mon(buf, 0x2000, 25, 10, moves=(33, 45), item=5, ability=9, iv=0x3FFFFFFF)
    mon(buf, 0x2020, 4, 11)
    mon(buf, 0x2100, 25, 12)
    for i, b in enumerate((bytes([0x53, 0x54, 0x00]) + encode_text("TRAINER"),
                           encode_text("HIKER"), encode_text("LEADER"))):
        buf[CLS + i * STRIDE:CLS + i * STRIDE + len(b)] = b
    return buf


def ctx_for(buf, mechanics=None):
    prof = Profile("t", "sha", "pokeemerald", "expansion", rom_tables={
        "trainers": {"addr": a(TBL), "stride": 36, "count": 3},
        "trainer_class_names": {"addr": a(CLS), "stride": STRIDE, "count": 3}}, mechanics=mechanics or {})
    return ExtractCtx("t", RomImage.from_bytes(bytes(buf)), prof, FakeTables(), Report())


def test_find_trainers_synthetic():
    buf = build_bytes()
    buf[TBL + T.T_NAME] = 0xFF                        # id 0: the all-zero entry with an empty name
    found = T.find_trainers(RomImage.from_bytes(bytes(buf)))
    assert (found["addr"], found["stride"], found["count"]) == (a(TBL), 36, 3)
    assert found["evidence"]


def test_find_trainers_steps_over_a_placeholder_to_the_real_end():
    """An empty-party entry (id 3) does not end the table: WATTSON after it is counted; the zeros after him do."""
    buf = build_bytes()
    buf[TBL + T.T_NAME] = 0xFF
    entry(buf, 3, "DUMMY", 2, 0, 0)
    entry(buf, 4, "WATTSON", 2, 0x2100, 1)
    found = T.find_trainers(RomImage.from_bytes(bytes(buf)))
    assert found["count"] == 5 and "1 empty placeholder" in found["evidence"][0]
    ctx = ctx_for(buf)
    ctx.profile.rom_tables["trainers"]["count"] = 5
    out = T.decode_trainers(ctx)
    assert out[3].get("placeholder") and out[3]["party"] == [] and out[4]["name"] == "Wattson"


def test_find_trainers_absent():
    assert T.find_trainers(RomImage.from_bytes(bytes(0x1000))) is None


def test_decode_trainer_synthetic():
    ctx = ctx_for(build_bytes())
    t = T.decode_trainers(ctx)
    assert [x["name"] for x in t] == ["", "Roxanne", "Brawly"]
    r = t[1]
    assert (r["class"], r["class_name"], r["double"], r["ai_flags"]) == (2, "Leader", True, 7)
    assert t[0]["class_name"] == "Pkmn Trainer"
    assert r["items"] == [{"item": 13, "item_name": "Item13"}]
    assert r["maps"] == [] and r["party_ptr"] == f"0x{a(0x2000):08X}"
    m0, m1 = r["party"]
    assert (m0["species"], m0["species_name"], m0["level"]) == (25, "Pikachu", 10)
    assert m0["moves"] == [33, 45] and m0["move_names"] == ["Move33", "Move45"]
    assert m0["computed_moves"] is False
    assert (m0["item"], m0["ability_name"]) == (5, "Ability9")
    assert m0["ivs"]["hp"] == 31 and m0["ivs"]["spd"] == 31
    assert m1["computed_moves"] is True and "ivs" not in m1
    assert m1["moves"] == [52, 33, 40, 99]            # Charmander Lv11: last four of five <= 11
    assert not ctx.report.undecoded_items


def test_nature_from_party_mon_byte_29():
    """TrainerMon byte 29: nature bits 0-4 (game order, 0 = Hardy), gender bits 5-6, shiny bit 7."""
    buf = build_bytes()
    buf[0x2100 + 29] = 3
    ctx = ctx_for(buf)
    t = T.decode_trainers(ctx)
    assert t[2]["party"][0]["nature"] == "Adamant"
    assert [m["nature"] for m in t[1]["party"]] == ["Hardy", "Hardy"]
    assert not ctx.report.undecoded_items                       # a nature is decoded, not an unread tail byte
    buf[0x2100 + 29] = 0xE3                                     # gender and shiny bits leave the nature alone
    assert T.decode_trainers(ctx_for(buf))[2]["party"][0]["nature"] == "Adamant"
    buf[0x2100 + 29] = 25                                       # past Quirky: no nature, reported
    ctx = ctx_for(buf)
    assert T.decode_trainers(ctx)[2]["party"][0]["nature"] is None
    assert [k for k, _, _ in ctx.report.undecoded_items] == ["trainer_mon_fields"]


RULE = {"trainer_ability": {"kind": "crc32_slot"}}


def test_ability_rule_crc32_slot():
    """With the profile's rule, a 0 ability field takes the species' slot CRC32(the 32 bytes) % 3; the expected
    slots were computed outside the code (zlib.crc32: Charmander Lv11 -> 1, Lv13 -> 2, Pikachu Lv12 -> 2, Lv10 -> 1).
    An empty slot steps down one slot at a time (expansion 1.9.3 battle_main.c, CreateNPCTrainerPartyFromTrainer)."""
    t = T.decode_trainers(ctx_for(build_bytes(), RULE))
    rox, charm = t[1]["party"]
    assert (rox["ability"], "ability_basis" in rox) == (9, False)         # a set ability field stays as it is
    assert (charm["ability"], charm["ability_name"], charm["ability_basis"]) == (94, "Ability94", "rule")
    pika = t[2]["party"][0]
    assert (pika["ability"], pika["ability_basis"]) == (31, "rule")       # slot 2: the hidden ability
    buf = build_bytes()
    buf[0x2100 + 26] = 10                                                  # slot 1, empty for Pikachu: slot 0
    assert T.decode_trainers(ctx_for(buf, RULE))[2]["party"][0]["ability"] == 9
    buf[0x2020 + 26] = 13                       # Charmander Lv13 hashes to slot 2, empty: one step down is slot 1
    assert T.decode_trainers(ctx_for(buf, RULE))[1]["party"][1]["ability"] == 94


def test_ability_without_rule_stays_unknown():
    charm = T.decode_trainers(ctx_for(build_bytes()))[1]["party"][1]
    assert (charm["ability"], charm["ability_name"], "ability_basis" in charm) == (None, None, False)


def test_default_moves_last_four():
    ls = [(1, 10), (1, 52), (4, 33), (7, 40), (9, 99), (13, 7)]
    assert T.default_moves(ls, 10) == [52, 33, 40, 99]
    assert T.default_moves(ls, 5) == [10, 52, 33]
    assert T.default_moves([(0, 88), (1, 10)], 20) == [10]      # on-evolution entries are not taught


def test_party_bad_pointer_reported():
    ctx = ctx_for(build_bytes(party_ptr_ok=False))
    r = T.decode_trainers(ctx)[1]
    assert r["party"] == [] and r["name"] == "Roxanne"
    assert [k for k, _, _ in ctx.report.undecoded_items] == ["trainer_party"]


def test_bad_mon_reported_and_skipped():
    buf = build_bytes()
    buf[0x2020 + 26] = 0                                        # level 0
    ctx = ctx_for(buf)
    r = T.decode_trainers(ctx)[1]
    assert len(r["party"]) == 1
    assert [k for k, _, _ in ctx.report.undecoded_items] == ["trainer_mon"]


def test_gender_from_the_music_gender_byte_bit_7():
    """F_TRAINER_FEMALE, whatever the name: the rival's player gender is read from it (story.build_bosses)."""
    buf = build_bytes()
    buf[TBL + 2 * 36 + T.T_MUSIC_GENDER] = 0x80 | 0x05      # Brawly: female bit set over a music id
    buf[TBL + 36 + T.T_MUSIC_GENDER] = 0x05
    t = T.decode_trainers(ctx_for(buf))
    assert (t[1]["gender"], t[2]["gender"]) == ("male", "female") and "variant" not in t[2]


def seaglass_ctx():
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    rom = RomImage(ROM_FILE)
    prof = load_profile(SEAGLASS)
    for name, fn in (("trainers", T.find_trainers), ("trainer_class_names", T.find_trainer_class_names)):
        f = dict(fn(rom))
        f["addr"] = f"0x{f['addr']:08X}"
        prof.rom_tables[name] = f
    return ExtractCtx(SEAGLASS, rom, prof, RomTables(rom, prof), Report())


@needs_rom
def test_seaglass_tables_found():
    rom = RomImage(ROM_FILE)
    t = T.find_trainers(rom)
    assert t["stride"] == 36 and t["count"] > 800
    c = T.find_trainer_class_names(rom)
    assert c["stride"] == 16 and c["count"] > 40


@needs_rom
def test_seaglass_roxanne_is_leader():
    ctx = seaglass_ctx()
    trainers = T.decode_trainers(ctx)
    rox = [x for x in trainers if x["name"] == "Roxanne"]
    assert rox and all(x["class_name"] == "Leader" and x["party"] for x in rox)
    assert not ctx.report.undecoded_items


@needs_rom
def test_seaglass_rival_genders():
    """Survey Q3 (d): every May row has the female bit, every Brendan row not."""
    trainers = T.decode_trainers(seaglass_ctx())
    assert {x["gender"] for x in trainers if x["name"] == "May"} == {"female"}
    assert {x["gender"] for x in trainers if x["name"] == "Brendan"} == {"male"}


@needs_rom
def test_seaglass_ability_rule_matches_the_live_battles():
    """Task 2 live report (fix round 4): the battle abilities read in RAM, and round 3's Brawly fight."""
    ctx = seaglass_ctx()
    ctx.profile.mechanics["trainer_ability"] = {"kind": "crc32_slot"}
    by_id = {x["id"]: x for x in T.decode_trainers(ctx)}
    seen = {(651, 0): "Levitate", (399, 0): "Inner Focus", (416, 0): "Speed Boost",
            (416, 1): "Neutralizing Gas", (760, 0): "Blaze", (760, 1): "Simple", (759, 0): "Static",
            (266, 0): "Sheer Force", (266, 1): "Telepathy", (266, 2): "Guts"}
    assert {k: by_id[k[0]]["party"][k[1]]["ability_name"] for k in seen} == seen
    assert all(m["nature"] == "Hardy" for k in seen for m in by_id[k[0]]["party"])
