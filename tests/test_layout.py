from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom import tables
from pipeline.rom.engine import ENGINE, engine_mismatch
from pipeline.rom.extract import items, trades, trainers
from pipeline.rom.layout import LayoutError, load_layout
from pipeline.rom.profile import load_profile

SEAGLASS = "seaglass-3.0-b9f4d332"
EMERALD = "emerald-us-f3ae0881"
SYM = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"


def _p(layout, engine=None):
    return SimpleNamespace(layout=layout, mechanics={"engine": engine} if engine else {})


def test_expansion_spec_matches_current_constants():
    s = load_layout(_p("expansion")).structs
    assert s["move"]["size"] == 0x38
    assert s["species"]["name"] == tables.SPECIES_NAME_OFF and s["species"]["name_len"] == tables.SPECIES_NAME_LEN
    assert s["ability_name"]["name_len"] == tables.ABILITY_NAME_LEN
    assert s["move"]["effect"] == tables.MOVE_EFFECT_OFF and s["move"]["pp"] == tables.MOVE_PP_OFF
    assert s["move"]["description"] == tables.MOVE_DESC_OFF and s["move"]["additional_effects"] == tables.MOVE_ADDL_PTR_OFF
    assert s["item"]["size"] == items.STRUCT_SIZE == 84 and s["item"]["name_len"] == tables.ITEM_NAME_LEN
    assert s["party_mon"]["size"] == trainers.M_STRIDE == 32
    assert s["trade"]["size"] == trades.INGAME_TRADE_SIZE == 60 and s["trade"]["nickname_len"] == trades.NICKNAME_BYTES
    assert s["trainer"]["size"] == 36  # the code only has Seaglass's measured stride; checked below


def test_expansion_strides_match_seaglass_profile():
    if not (rom_dir(SEAGLASS) / "profile.json").exists():
        pytest.skip("no Seaglass profile")
    rt, s = load_profile(SEAGLASS).rom_tables, load_layout(_p("expansion")).structs
    for table, struct in [("species", "species"), ("moves", "move"), ("abilities", "ability_name"), ("items", "item"),
                          ("trainers", "trainer"), ("wild_headers", "wild_header")]:
        assert s[struct]["size"] == rt[table]["stride"], table


def test_vanilla_spec_matches_facts():
    s = load_layout(_p("vanilla")).structs
    assert (s["species"]["size"], s["move"]["size"], s["item"]["size"], s["trainer"]["size"]) == (28, 12, 44, 40)
    assert s["evolution"]["size"] == 8
    # partyFlags bit 0 = custom moves, bit 1 = held item: 8 bytes without moves, 16 with
    assert s["party_mon"]["size"] == {"0": 8, "1": 16, "2": 8, "3": 16}
    assert s["species"]["name_len"] == 11 and s["move"]["name_len"] == 13
    assert s["item"]["name_len"] == 14 and s["trade"]["size"] == 60 and s["wild_header"]["size"] == 20


def test_unknown_layout_raises():
    with pytest.raises(LayoutError, match="cfru"):
        load_layout(_p("cfru"))


def test_both_specs_have_the_same_struct_keys():
    a, b = load_layout(_p("expansion")), load_layout(_p("vanilla"))
    assert a.name != b.name
    assert set(a.structs) == set(b.structs)


def test_engine_mismatch_accepts_vanilla_pokeemerald():
    assert engine_mismatch(_p("vanilla", "pokeemerald")) is None
    msg = engine_mismatch(_p("expansion", "pokeemerald"))
    assert msg and "pokeemerald" in msg and ENGINE in msg
    assert "not recorded" in engine_mismatch(_p("vanilla"))
    assert engine_mismatch(_p("expansion", ENGINE)) is None


def test_vanilla_spec_reads_emerald_base_stats():
    roms = sorted((rom_dir(EMERALD) / "rom").glob("*.gba"))
    sym = rom_dir(EMERALD).parents[1] / "pipeline/rom/data/symbols" / f"{SYM}.sym"
    if not roms or not sym.exists():
        pytest.skip("no Emerald ROM / symbols file")
    from pipeline.world.rom_image import RomImage
    addr = next(int(ln.split()[0], 16) for ln in sym.read_text().splitlines() if ln.split()[-1] == "gSpeciesInfo")
    rom, sp = RomImage(roms[0]), load_layout(_p("vanilla")).structs["species"]
    # field order in the struct: hp, atk, def, spe, spa, spd
    for species_id, want in [(1, (45, 49, 49, 45, 65, 65)), (277, (40, 45, 35, 70, 65, 55))]:
        base = addr + species_id * sp["size"] + sp["base_stats"]
        assert tuple(rom.bytes_at(base, 6)) == want, species_id
