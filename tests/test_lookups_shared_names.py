"""A name shared by several keys (two Vulpix forms, two areas, items, PC boxes) is refused as ambiguous, its
suggestions labelled with the key to pass instead (note 350)."""
import json

import pytest

from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.rules import Rules

PIKAS = [25, *range(1001, 1010)]


@pytest.fixture
def ex(tmp_path):
    species = {"37": {"name": "Vulpix", "types": ["Fire", "Fire"]},
               "961": {"name": "Vulpix", "types": ["Ice", "Fairy"]},
               "52": {"name": "Meowth", "types": ["Normal", "Normal"]},
               "953": {"name": "Meowth", "types": ["Dark"]},
               "133": {"name": "Eevee", "types": ["Normal"]},
               **{str(i): {"name": "Pikachu", "types": ["Electric"]} for i in PIKAS}}
    files = {"species": species,
             "areas": {"areas": [{"id": "safari-a", "name": "Safari Zone", "maps": []},
                                 {"id": "safari-b", "name": "Safari Zone", "maps": []}]},
             "items": {"10": {"name": "Poke Doll"}, "11": {"name": "Poke Doll"}}}
    for k, v in files.items():
        (tmp_path / f"{k}.json").write_text(json.dumps(v))
    return L.Extracted(tmp_path)


AMBIG = "'{}' names more than one {}; pass an id"
VULPIX = ["Vulpix (37, Fire)", "Vulpix (961, Ice/Fairy)"]


def test_shared_species_name_is_ambiguous_with_labelled_ids(ex):
    out = L.species_info(ex, name="Vulpix")
    assert out["error"] == AMBIG.format("Vulpix", "species") and out["did_you_mean"] == VULPIX


def test_either_id_returns_that_species(ex):
    assert L.species_info(ex, name="37")["types"] == ["Fire", "Fire"]
    assert L.species_info(ex, name=961)["types"] == ["Ice", "Fairy"]


@pytest.mark.parametrize("q", ["vulpix", "  Vulpix  ", "VULPIX", "vul pix"])
def test_case_and_spaces_still_ambiguous(ex, q):
    out = L.species_info(ex, name=q)
    assert "names more than one species" in out["error"] and out["did_you_mean"] == VULPIX


def test_prefix_on_only_the_shared_name_is_ambiguous_unique_prefix_resolves(ex):
    out = L.species_info(ex, name="vulpi")
    assert "names more than one species" in out["error"] and out["did_you_mean"] == VULPIX
    assert L.species_info(ex, name="eev")["id"] == 133


def test_typo_near_shared_name_is_unknown_with_distinct_labelled_suggestions(ex):
    out = L.species_info(ex, name="Vulpx")
    assert out["error"] == "unknown species: 'Vulpx'"
    assert out["did_you_mean"] == VULPIX and len(set(out["did_you_mean"])) == len(out["did_you_mean"])


def test_mono_type_shown_once(ex):
    assert L.species_info(ex, name="Meowth")["did_you_mean"] == ["Meowth (52, Normal)", "Meowth (953, Dark)"]


def test_unique_name_id_and_nonsense(ex):
    assert L.species_info(ex, name="Eevee")["id"] == 133
    assert L.species_info(ex, name="133")["id"] == 133
    out = L.species_info(ex, name="Qzxwv")
    assert out == {"error": "unknown species: 'Qzxwv'", "did_you_mean": []}


def test_name_shared_by_many_species_lists_every_id(ex):
    out = L.species_info(ex, name="Pikachu")
    assert "names more than one species" in out["error"]
    assert out["did_you_mean"] == [f"Pikachu ({i}, Electric)" for i in PIKAS]


def test_shared_area_name(ex):
    out = L.area_info(ex, area="Safari Zone")
    assert out["error"] == AMBIG.format("Safari Zone", "area")
    assert out["did_you_mean"] == ["Safari Zone (safari-a)", "Safari Zone (safari-b)"]


def test_shared_item_name_and_its_id(ex):
    out = L.find_item(ex, name="Poke Doll")
    assert out["error"] == AMBIG.format("Poke Doll", "item")
    assert out["did_you_mean"] == ["Poke Doll (10)", "Poke Doll (11)"]
    assert L.find_item(ex, name="11")["id"] == 11


def test_shared_box_name(ex):
    storage = {"current_box": 0, "boxes": [{"index": i, "name": n, "mons": []}
                                           for i, n in enumerate(["Spare", "Spare", "Dead"])]}
    out = L.pc(ex, None, None, Rules(), box="Spare", storage=storage)
    assert out["error"] == AMBIG.format("Spare", "box") and out["did_you_mean"] == ["Spare (0)", "Spare (1)"]
    assert L.pc(ex, None, None, Rules(), box="Dead", storage=storage)["boxes"][0]["box"] == 2
