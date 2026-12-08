import json

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract import items as it

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


def dec(desc="", bu=0, param=0, he="NONE", fu=1, gen=9, name="X"):
    return it.decode_effect({"name": name, "description": desc, "battle_usage": bu, "hold_param": param,
                             "hold_effect_name": he, "field_use": fu}, gen)[0]


def test_heal_hp_from_param_and_description():
    assert dec("Restores the HP of a Pokémon by 20 points.", 1, 20) == {"heal_hp": 20}
    assert dec("Fully restores the HP of a Pokémon.", 1, 255) == {"heal_full": True}
    assert dec("A bitter powder that restores HP by 60 points.", 1, 0) == {"heal_hp": 60}   # param empty
    assert dec("A hold item that restores the user's HP a little.", 1, 25, "RESTORE_PCT_HP") == \
        {"heal_percent": 25}
    assert dec("PokéBlock ingredient. Plant in loamy soil.", 1, 0) == {}                        # undecodable


def test_full_restore_heals_and_cures():
    e = dec("Fully restores the HP and status of a Pokémon.", 3, 255)
    assert e["heal_full"] is True and set(e["cure"]) >= {"poison", "burn", "sleep", "paralysis", "freeze"}


def test_cures():
    assert dec("Heals a poisoned Pokémon.", 2) == {"cure": ["poison"]}
    assert dec("Heals a paralyzed Pokémon.", 2) == {"cure": ["paralysis"]}
    assert dec("Heals Pokémon of a burn.", 2) == {"cure": ["burn"]}
    assert dec("Defrosts a frozen Pokémon.", 2) == {"cure": ["freeze"]}
    assert dec("Awakens a sleeping Pokémon.", 2) == {"cure": ["sleep"]}
    assert dec("A glass flute that snaps Pokémon out of confusion.", 2) == {"cure": ["confusion"]}
    assert dec("A glass flute that snaps Pokémon out of attraction.", 2) == {"cure": ["infatuation"]}
    full = dec("Heals all the status problems of one Pokémon.", 2)["cure"]
    assert set(full) == {"poison", "burn", "freeze", "sleep", "paralysis", "confusion"}
    assert dec("something unreadable", 2) == {}


def test_revive_pp():
    assert dec("Revives a fainted Pokémon with half its HP.", 9) == {"revive": "half"}
    assert dec("Revives a fainted Pokémon with all its HP.", 9) == {"revive": "full"}
    assert dec("A very bitter herb that revives a fainted Pokémon.", 9) == {}
    assert dec("Restores the PP of a selected move by 10.", 10, 10, fu=5) == {"pp": {"amount": 10, "all_moves": False}}
    assert dec("Restores the PP of all moves by 10.", 10, 10, fu=1) == {"pp": {"amount": 10, "all_moves": True}}
    assert dec("Fully restores the PP of a selected move.", 10, 255, fu=5) == \
        {"pp": {"amount": "full", "all_moves": False}}


def test_stat_stage_by_generation():
    d = "Sharply raises stat Attack during one battle."
    assert dec(d, 4, 2, fu=4, gen=9) == {"stat_stage": {"atk": 2}}
    assert dec(d, 4, 2, fu=4, gen=6) == {"stat_stage": {"atk": 1}}
    assert dec("Sharply raises stat Sp. Atk during one battle.", 4, 2, gen=9) == {"stat_stage": {"spa": 2}}
    assert dec("Sharply raises move accuracy during one battle.", 4, 2, gen=9) == {"stat_stage": {"acc": 2}}
    assert dec("Raises the critical-hit ratio during one battle.", 6) == {"stat_stage": {"crit": 2}}
    assert dec("Raises every stat during one battle by one stage.", 11) == \
        {"stat_stage": {"atk": 1, "def": 1, "spa": 1, "spd": 1, "spe": 1}}
    assert dec("Prevents stat reduction when used in battle.", 5) == {}


def test_level_up_evolution_ev():
    assert dec("Raises the level of a Pokémon by one.") == {"level_up": True}
    assert dec("Makes certain species of Pokémon evolve.") == {"evolution": True}
    assert dec("Enables PKMN holding\ntheir Mega Stone to\nMega Evolve.") == {}       # the Mega Ring: not an evolution item
    assert dec("A hold item that raises the Sp. Def of Clamperl.", he="DEEP_SEA_SCALE") == {}
    assert dec("Raises the base Attack stat of one Pokémon.") == {"ev": {"atk": 10}}
    assert dec("Raises the base HP of one Pokémon.") == {"ev": {"hp": 10}}
    assert dec("An item that raises the base Sp. Def. of a Pokémon.") == {"ev": {"spd": 1}}
    assert dec("A tool used for catching wild Pokémon.", 8) == {}


def test_sources_are_recorded():
    _, src = it.decode_effect({"name": "Potion", "description": "Restores the HP of a Pokémon by 20 points.",
                               "battle_usage": 1, "hold_param": 20, "hold_effect_name": "NONE", "field_use": 1}, 9)
    assert src["heal_hp"] == "battle_usage+hold_param"
    _, src = it.decode_effect({"name": "Antidote", "description": "Heals a poisoned Pokémon.", "battle_usage": 2,
                               "hold_param": 0, "hold_effect_name": "NONE", "field_use": 1}, 9)
    assert src["cure"] == "battle_usage+description"


@needs_rom
def test_seaglass_effects():
    d = json.loads((rom_dir(SEAGLASS) / "extracted" / "items.json").read_text())
    by = {v["name"]: v for v in d.values()}
    assert by["Potion"]["effect"] == {"heal_hp": 20}
    assert by["Super Potion"]["effect"] == {"heal_hp": 60}
    assert by["Max Potion"]["effect"] == {"heal_full": True}
    assert by["Antidote"]["effect"] == {"cure": ["poison"]}
    assert set(by["Full Heal"]["effect"]["cure"]) >= {"poison", "burn", "sleep", "paralysis", "freeze"}
    assert by["Revive"]["effect"] == {"revive": "half"} and by["Max Revive"]["effect"] == {"revive": "full"}
    assert by["X Attack"]["effect"]["stat_stage"]["atk"] >= 1
    assert by["Rare Candy"]["effect"] == {"level_up": True}
    assert by["Fire Stone"]["effect"] == {"evolution": True}
    assert by["Poké Ball"]["effect"] == {} and by["Leftovers"]["effect"] == {}
    assert by["Ether"]["effect"]["pp"]["all_moves"] is False
    assert by["Potion"]["effect_source"]["heal_hp"] == "battle_usage+hold_param"


@pytest.mark.parametrize("tree", ["exp1152", "hns"])
def test_decode_effect_numbers_match_the_1_15_2_headers(tree):
    """decode_effect's battle_usage (EFFECT_ITEM_*) and field_use (ITEM_USE_*) numbers are 1.15.2's
    (include/constants/items.h enum ItemType / enum EffectItem)."""
    import re
    from pathlib import Path
    h = Path(__file__).resolve().parents[1] / ".scratch" / tree / "include" / "constants" / "items.h"
    if not h.exists():
        pytest.skip(f"{h} not present")
    ids = {}
    for body in re.findall(r"enum (?:ItemType|EffectItem)\s*\{(.*?)\}", h.read_text(), re.S):
        n = 0
        for name, val in re.findall(r"^\s*(\w+)\s*(?:=\s*(\d+))?\s*,", re.sub(r"//.*", "", body), re.M):
            n = int(val) if val else n
            ids[name] = n
            n += 1
    assert {k: ids[k] for k in ("EFFECT_ITEM_RESTORE_HP", "EFFECT_ITEM_CURE_STATUS", "EFFECT_ITEM_HEAL_AND_CURE_STATUS",
                                "EFFECT_ITEM_INCREASE_STAT", "EFFECT_ITEM_REVIVE", "EFFECT_ITEM_RESTORE_PP",
                                "ITEM_USE_PARTY_MENU_MOVES")} == {
        "EFFECT_ITEM_RESTORE_HP": 1, "EFFECT_ITEM_CURE_STATUS": 2, "EFFECT_ITEM_HEAL_AND_CURE_STATUS": 3,
        "EFFECT_ITEM_INCREASE_STAT": 4, "EFFECT_ITEM_REVIVE": 9, "EFFECT_ITEM_RESTORE_PP": 10,
        "ITEM_USE_PARTY_MENU_MOVES": 5}
