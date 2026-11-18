"""PC storage: discovery on synthetic RAM (pure), the reader, growth rates and stats."""

import struct

import pytest

from pipeline.rom.discover import Found, run_discovery
from pipeline.rom.discover.storage import step_storage
from pipeline.rom.profile import Profile, Symbol
from pipeline.rom.charmap import encode_text
from pipeline.state.storage import (GROWTH, calc_stats, decode_box_mon, exp_for_level, find_storage,
                                    level_from_exp, read_storage)
from tests.helpers.mon_builder import build_party_mon

EW, IW = 0x02000000, 0x03000000
PTR = IW + 0x51C0
BASE = EW + 0xFF74
BOXES, PER_BOX, SIZE = 14, 30, 80
NAMES_OFF = 4 + BOXES * PER_BOX * SIZE
SPECIES = {"280": {"name": "Ralts", "base": dict(hp=28, atk=25, **{"def": 25}, spe=40, spa=45, spd=35),
                   "growth_rate": "slow"}}


def storage_bytes(cur=0, names=None, mons=None):
    names = names or [f"BOX{i + 1}" for i in range(BOXES)]
    b = bytearray(NAMES_OFF + 9 * BOXES + BOXES)
    b[0] = cur
    for (box, slot), raw in (mons or {}).items():
        o = 4 + (box * PER_BOX + slot) * SIZE
        b[o:o + SIZE] = raw[:SIZE]
    for i, n in enumerate(names):
        e = encode_text(n)[:8] + b"\xff"
        b[NAMES_OFF + 9 * i:NAMES_OFF + 9 * i + len(e)] = e
    return bytes(b)


class Fake:
    def __init__(self, st, base=BASE, ptr=PTR, decoy=True):
        self.ew = bytearray(0x40000)
        self.iw = bytearray(0x8000)
        self.put(base, st)
        if decoy:                                      # a second copy of the names with no pointer to it
            self.put(EW + 0x2A000, st)
        struct.pack_into("<I", self.iw, ptr - IW, base)

    def put(self, addr, data):
        self.ew[addr - EW:addr - EW + len(data)] = data

    def read(self, addr, n):
        if addr >= IW:
            return bytes(self.iw[addr - IW:addr - IW + n])
        return bytes(self.ew[addr - EW:addr - EW + n])

    def read_many(self, reqs):
        return [self.read(a, n) for a, n in reqs]


def profile(found):
    return Profile(rom_id="t", sha1="", base="b", layout="expansion", symbols=found.symbols, layouts=found.layouts)


def boxed(**kw):
    return build_party_mon(layout="expansion", **kw)[:80]


def test_discovery_finds_pointer_geometry_and_names():
    fake = Fake(storage_bytes(cur=2))
    out = Found(symbols={"gSaveBlock2Ptr": Symbol(PTR - 4, 4, ["t"])})
    assert step_storage(fake, out)
    assert out.symbols["gPokemonStoragePtr"].addr == PTR
    lay = out.layouts["Storage"]
    assert (lay["boxes"], lay["per_box"], lay["mon_size"], lay["names_off"]) == (14, 30, 80, NAMES_OFF)
    assert lay["evidence"] and "currentBox byte = 2" in " ".join(lay["evidence"])
    st = read_storage(fake, profile(out), SPECIES)
    assert st["current_box"] == 2 and [b["name"] for b in st["boxes"]][:2] == ["BOX1", "BOX2"]
    assert len(st["boxes"]) == 14 and all(b["mons"] == [] for b in st["boxes"])


def test_renamed_boxes_decode():
    names = ["COMICS", "BATTLE", "BOX3"] + [f"BOX{i}" for i in range(4, 15)]
    fake = Fake(storage_bytes(names=names))
    out = Found()
    assert step_storage(fake, out)
    st = read_storage(fake, profile(out), SPECIES)
    assert [b["name"] for b in st["boxes"]][:3] == ["COMICS", "BATTLE", "BOX3"]


def test_one_boxed_mon_gets_level_and_stats_and_pointer_moves():
    raw = boxed(species=280, exp=1250, ivs=(31, 31, 31, 31, 31, 31), nickname="KIRI")
    fake = Fake(storage_bytes(mons={(1, 4): raw}))
    out = Found()
    assert step_storage(fake, out)
    assert "checksum" in " ".join(out.layouts["Storage"]["evidence"]) and "1 boxed" in " ".join(out.layouts["Storage"]["evidence"])
    prof = profile(out)
    moved = Fake(storage_bytes(mons={(1, 4): raw}), base=EW + 0x13000)      # pointer value moved, symbol fixed
    st = read_storage(moved, prof, SPECIES)
    (slot,) = st["boxes"][1]["mons"]
    m = slot["mon"]
    assert slot["slot"] == 4 and m.nickname == "KIRI" and m.species == 280
    assert m.level == level_from_exp(1250, "slow") == 10          # 5*1000/4 = 1250
    s = calc_stats(SPECIES["280"]["base"], m.ivs, m.evs, 10, m.nature)
    assert m.max_hp == m.hp == s.pop("hp") and m.stats == s


def test_bad_checksum_box_slot():
    raw = bytearray(boxed(species=280))
    raw[40] ^= 1
    fake = Fake(storage_bytes(mons={(0, 0): bytes(raw)}), decoy=False)
    out = Found(symbols={"gPokemonStoragePtr": Symbol(PTR, 4, ["t"])},
                layouts={"Storage": {"boxes": 14, "per_box": 30, "mon_size": 80, "boxes_off": 4, "names_off": NAMES_OFF}})
    st = read_storage(fake, profile(out), SPECIES)
    assert st["boxes"][0]["mons"] == [{"slot": 0, "mon": {"bad_checksum": True}}]


def test_unknown_species_has_no_level():
    m = decode_box_mon(boxed(species=300), "expansion", SPECIES)
    assert m.species == 300 and m.level is None and m.hp is None and m.max_hp is None and m.stats == {}


def test_not_discovered_without_profile_entry():
    fake = Fake(storage_bytes())
    out = Found()
    assert read_storage(fake, profile(out), SPECIES) == {"current_box": "not_discovered", "boxes": "not_discovered"}


def test_no_pointer_is_pending_and_names_alone_are_not_enough():
    fake = Fake(storage_bytes())
    struct.pack_into("<I", fake.iw, PTR - IW, 0)
    out = Found()
    assert step_storage(fake, out) is False and "gPokemonStoragePtr" in out.pending


def test_current_box_out_of_range_rejected():
    fake = Fake(storage_bytes(cur=14))
    out = Found()
    assert step_storage(fake, out) is False


def test_pointer_to_wrong_geometry_rejected():
    fake = Fake(storage_bytes())
    struct.pack_into("<I", fake.iw, PTR - IW, BASE + 7)         # names would sit at a non-multiple distance
    assert step_storage(fake, Found()) is False


def test_discovery_step_never_asks_or_presses():
    fake = Fake(storage_bytes())

    def ask(q):
        raise AssertionError("storage step must not ask")

    out = Found()
    run_discovery(fake, ask, "expansion", out, only={"storage"})
    assert "gPokemonStoragePtr" in out.symbols


def test_find_storage_ranks_checksummed_mon_geometry_first():
    fake = Fake(storage_bytes(mons={(0, 0): boxed(species=280)}), decoy=False)
    snap = {EW: bytes(fake.ew), IW: bytes(fake.iw)}
    c = find_storage(snap, "expansion")
    assert c[0]["mon_size"] == 80 and c[0]["mons"] == 1


# -- growth rates and stats ---------------------------------------------------------------
@pytest.mark.parametrize("rate", GROWTH)
def test_level_at_boundary(rate):
    assert level_from_exp(0, rate) == 1 and exp_for_level(1, rate) == 0
    for n in range(2, 101):
        e = exp_for_level(n, rate)
        assert level_from_exp(e, rate) == n
        assert level_from_exp(e - 1, rate) == n - 1
    assert level_from_exp(10 ** 9, rate) == 100


@pytest.mark.parametrize("rate,lv,exp", [
    ("medium_fast", 100, 1_000_000), ("erratic", 100, 600_000), ("fluctuating", 100, 1_640_000),
    ("medium_slow", 100, 1_059_860), ("medium_slow", 10, 560), ("fast", 100, 800_000), ("slow", 100, 1_250_000),
    ("fluctuating", 10, 540), ("erratic", 50, 125_000)])
def test_known_experience_points(rate, lv, exp):
    assert exp_for_level(lv, rate) == exp


def test_stats_formula_known_pokemon():
    bulba = dict(hp=45, atk=49, **{"def": 49}, spe=45, spa=65, spd=65)
    ivs = dict.fromkeys(("hp", "atk", "def", "spe", "spa", "spd"), 31)
    evs = dict.fromkeys(("hp", "atk", "def", "spe", "spa", "spd"), 0)
    assert calc_stats(bulba, ivs, evs, 100, 0) == dict(hp=231, atk=134, **{"def": 134}, spe=126, spa=166, spd=166)
    # Adamant (3): +atk -spa
    s = calc_stats(bulba, ivs, evs, 100, 3)
    assert s["atk"] == 147 and s["spa"] == 149


# a real level-9 Torchic read from the live party (Seaglass): stored level, max HP and stats
TORCHIC = bytes.fromhex(
    "ac696ed68a371abac2e3e8ebdde2dbe7ffff0202bcd9e6e0dde3ee00c9fd0b00d95e746c2e5c9473260cb553264ef16d2ba39b6"
    "8265e746c2c5e596c125e746c0676656c225b746a265c746c265e746c0000000009ff11001c0010000c00100012000e00")
TORCHIC_BASE = dict(hp=45, atk=60, **{"def": 40}, spe=45, spa=70, spd=50)


def test_stats_match_a_live_party_pokemon_and_box_decode_agrees():
    from pipeline.state.pokemon import decode_party_mon
    mon = decode_party_mon(TORCHIC, "expansion")
    lv = level_from_exp(mon.exp, "medium_slow")
    got = calc_stats(TORCHIC_BASE, mon.ivs, mon.evs, lv, mon.nature)
    assert lv == mon.level == 9
    assert got.pop("hp") == mon.max_hp == 28 and got == mon.stats
    boxed_mon = decode_box_mon(TORCHIC[:80], "expansion", {str(mon.species): {"base": TORCHIC_BASE, "growth_rate": "medium_slow"}})
    assert (boxed_mon.level, boxed_mon.max_hp, boxed_mon.stats) == (9, 28, mon.stats)
    assert boxed_mon.hp == mon.hp == 17          # live Seaglass bytes: hpLost 11 at 0x1E = 28 - 17


# Expansion keeps damage and status in the box (Gen 8+ PC: no heal on deposit): hpLost is the 14 low bits of the
# u16 at 0x1E, compressedStatus the high nibble of byte 0x1B (expansion 1.9.3 include/pokemon.h struct BoxPokemon).
HURT_SPECIES = {"280": {"base": dict(hp=95, atk=25, **{"def": 25}, spe=40, spa=45, spd=35), "growth_rate": "slow"}}


def hurt_box(hp_lost=0, nibble=0, layout="expansion", species=280):
    raw = bytearray(build_party_mon(layout=layout, species=species, exp=1250)[:80])   # Lv. 10, max HP 40
    struct.pack_into("<H", raw, 0x1E, struct.unpack_from("<H", raw, 0x1E)[0] | hp_lost)
    raw[0x1B] |= nibble << 4
    return bytes(raw)


def test_box_mon_keeps_damage_and_status():
    from pipeline.nuzlocke.lookups import status_name
    m = decode_box_mon(hurt_box(hp_lost=17, nibble=6), "expansion", HURT_SPECIES)
    assert (m.level, m.max_hp, m.hp) == (10, 40, 23)
    assert status_name(m.status) == "poison"
    assert status_name(decode_box_mon(hurt_box(nibble=3), "expansion", HURT_SPECIES).status) == "sleep"
    assert status_name(decode_box_mon(hurt_box(nibble=10), "expansion", HURT_SPECIES).status) == "bad poison"
    assert decode_box_mon(hurt_box(nibble=15), "expansion", HURT_SPECIES).status == 0   # past the table: none


def test_box_mon_hp_lost_beyond_max_is_zero():
    assert decode_box_mon(hurt_box(hp_lost=100), "expansion", HURT_SPECIES).hp == 0


def test_vanilla_box_mon_is_full_and_healthy():
    m = decode_box_mon(hurt_box(hp_lost=17, nibble=6, layout="vanilla"), "vanilla", HURT_SPECIES)
    assert (m.hp, m.max_hp, m.status) == (40, 40, 0)


def test_unknown_species_box_mon_hp_stays_unknown():
    m = decode_box_mon(hurt_box(hp_lost=17, nibble=6, species=300), "expansion", HURT_SPECIES)
    assert m.hp is None and m.max_hp is None and m.level is None
