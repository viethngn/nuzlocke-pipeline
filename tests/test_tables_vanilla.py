"""RomTables and discover_tables on vanilla Pokemon Emerald (pret pokeemerald, layout "vanilla")."""
import glob
import json
from pathlib import Path

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.layout import load_layout
from pipeline.rom.profile import from_dict
from pipeline.rom.symbols import parse_sym, sym_file_for
from pipeline.rom.tables import RomTables, TablesError, TYPE_NAMES, discover_tables, tables_json
from pipeline.world.rom_image import RomImage

EMERALD = "emerald-us-f3ae0881"
_ROMS = glob.glob(str(rom_dir(EMERALD) / "rom" / "*.gba"))
needs_rom = pytest.mark.skipif(not _ROMS, reason="Emerald ROM not present")
TABLES = ("species", "moves", "abilities", "items", "type_chart")


def _profile(**rom_tables):
    """In-memory copy of the real profile (never saved) with the given rom_tables."""
    p = from_dict(json.loads((rom_dir(EMERALD) / "profile.json").read_text()))
    p.rom_tables = rom_tables
    return p


@pytest.fixture(scope="module")
def emerald():
    rom = RomImage(Path(_ROMS[0]))
    prof = _profile()
    syms = parse_sym(sym_file_for(prof.sha1).read_text())
    found = discover_tables(rom, load_layout(prof), syms)
    prof.rom_tables = found
    return rom, prof, RomTables(rom, prof), syms, found


@needs_rom
def test_species(emerald):
    _, _, t, _, _ = emerald
    b = t.species(1)
    assert b.name == "BULBASAUR"
    assert tuple(b.base[k] for k in ("hp", "atk", "def", "spe", "spa", "spd")) == (45, 49, 49, 45, 65, 65)
    tr = t.species(277)
    assert tr.name == "TREECKO"
    assert tuple(tr.base[k] for k in ("hp", "atk", "def", "spe", "spa", "spd")) == (40, 45, 35, 70, 65, 55)
    assert tr.types == (12, 12)                       # TYPE_GRASS 12 (pret include/constants/pokemon.h)
    assert [t.ability(a).name for a in tr.abilities if a] == ["OVERGROW"]
    with pytest.raises(TablesError):
        t.species(412)                                # SPECIES_EGG == NUM_SPECIES: one past the table


@needs_rom
def test_moves(emerald):
    _, _, t, _, _ = emerald
    m = t.move(33)
    assert (m.name, m.power, m.accuracy, m.pp, m.type, m.category) == ("TACKLE", 35, 95, 35, 0, 0)
    assert CATEGORY[t.move(53).category] == "Special" and t.move(53).name == "FLAMETHROWER"   # Fire is a special type
    assert (t.move(45).name, t.move(45).power, CATEGORY[t.move(45).category]) == ("GROWL", 0, "Status")


CATEGORY = {0: "Physical", 1: "Special", 2: "Status"}


@needs_rom
def test_items(emerald):
    _, _, t, _, _ = emerald
    potion = t.item(t.item_id("POTION"))
    assert (potion.name, potion.price, potion.pocket) == ("POTION", 300, 1)


@needs_rom
def test_type_chart(emerald):
    _, _, t, _, _ = emerald
    c = t.type_chart()
    assert c["Water"]["Fire"] == 2.0 and c["Electric"]["Ground"] == 0 and c["Normal"]["Ghost"] == 0
    assert c["Fire"]["Water"] == 0.5 and c["Normal"]["Normal"] == 1.0
    # same names and shape as the expansion chart (Fairy and Stellar exist as 1.0 rows)
    assert set(c) == set(TYPE_NAMES.values()) and all(set(r) == set(TYPE_NAMES.values()) for r in c.values())


@needs_rom
def test_learnset_and_evolutions(emerald):
    _, _, t, _, _ = emerald
    # pret src/data/pokemon/level_up_learnsets.h sTreeckoLevelUpLearnset: POUND 1, LEER 1, ABSORB 6 ... GIGA_DRAIN 46
    ls = [(lv, t.move(m).name) for lv, m in t.learnset(277)]
    assert ls[:3] == [(1, "POUND"), (1, "LEER"), (6, "ABSORB")] and ls[-1] == (46, "GIGA DRAIN") and len(ls) == 11
    # pret src/data/pokemon/evolution.h
    assert [(e["method"], e["param"], t.species(e["target"]).name) for e in t.evolutions(4)] == [(4, 16, "CHARMELEON")]
    (e,) = t.evolutions(25)                           # EVO_ITEM (7), ITEM_THUNDER_STONE -> RAICHU
    assert (e["method"], t.item(e["param"]).name, t.species(e["target"]).name) == (7, "THUNDERSTONE", "RAICHU")


@needs_rom
def test_symbol_less_path_matches_symbols(emerald):
    rom, prof, _, syms, with_syms = emerald
    layout = load_layout(prof)
    without = discover_tables(rom, layout, None)
    for n in TABLES + ("learnsets", "evolutions"):
        a, b = with_syms[n], without[n]
        assert (a["addr"], a["stride"], a["count"]) == (b["addr"], b["stride"], b["count"]), n
        assert "pret symbols" in a["evidence"][0] and "anchor finder" in b["evidence"][0], n


@needs_rom
def test_wrong_symbol_is_rejected_and_finder_takes_over(emerald):
    rom, prof, _, syms, with_syms = emerald
    bad = dict(syms, gSpeciesInfo=syms["gSpeciesInfo"] + 4)
    t = discover_tables(rom, load_layout(prof), bad)["species"]
    assert t["addr"] == with_syms["species"]["addr"]
    ev = " ".join(t["evidence"])
    assert "gSpeciesInfo" in ev and "failed its anchor check" in ev and "anchor finder" in ev


@needs_rom
def test_tables_json_counts(emerald):
    rom, prof, _, _, _ = emerald
    out = tables_json(rom, prof)
    # pret: NUM_SPECIES 412 (SPECIES_EGG, include/constants/species.h) -> ids 1..411; MOVES_COUNT 355 ->
    # 1..354; ITEMS_COUNT 377 -> 1..376; ABILITIES_COUNT 78 (include/constants/abilities.h)
    assert (len(out["species"]), len(out["moves"]), len(out["items"])) == (411, 354, 376)
    assert out["counts"]["species"]["size"] == 412 and out["counts"]["items"]["size"] == 377
    assert prof.rom_tables["moves"]["count"] == 355 and prof.rom_tables["abilities"]["count"] == 78
    assert out["species"][0]["name"] == "BULBASAUR" and out["species"][0]["types"] == ["Grass", "Poison"]
