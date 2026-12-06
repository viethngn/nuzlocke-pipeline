"""Vanilla battle_text: a `field.*` phrase pret's string table lacks is None (the ROM never prints it), not False; the
field tracker skips None; Seaglass's phrase_check is untouched; gBattleWeather is seeded from pret."""
import json
from pathlib import Path

import pytest

from pipeline import paths
from pipeline.battle.field import PHRASES, FieldTracker
from pipeline.rom.extract.battle_text import read_battle_text
from pipeline.rom.profile import Profile, from_dict
from pipeline.rom.symbols import load_and_apply
from pipeline.world.rom_image import RomImage

EMERALD = paths.rom_dir("emerald-us-f3ae0881")
SEAGLASS = paths.rom_dir("seaglass-3.0-b9f4d332")
EMERALD_ROM = next(iter(sorted((EMERALD / "rom").glob("*.gba"))), None)
SEAGLASS_ROM = next(iter(sorted((SEAGLASS / "rom").glob("*.gba"))), None)
EMERALD_SHA1 = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"


@pytest.fixture(scope="module")
def vanilla_check():
    if EMERALD_ROM is None:
        pytest.skip("Emerald ROM not present")
    return read_battle_text(RomImage.from_bytes(EMERALD_ROM.read_bytes()), "vanilla")["phrase_check"]


def test_vanilla_expansion_only_field_phrases_are_none_and_real_ones_true(vanilla_check):
    nones = sorted(k for k, v in vanilla_check.items() if v is None)
    assert len(nones) == 26 and all(k.startswith("field.") for k in nones)
    for k in ("field.screen_end.no longer protected by safeguard", "conditions.taunt.fell for the taunt!",
              "conditions.torment.was subjected to torment!", "conditions.spikes.spikes were scattered all around",
              "conditions.spikes.blew away spikes!"):
        assert vanilla_check[k] is True, k
    assert vanilla_check["conditions.gravity.gravity intensified!"] is False     # conditions.* stay False, never None
    assert not any(v is None for k, v in vanilla_check.items() if not k.startswith("field."))


def feed(check, *lines):
    t = FieldTracker(check)
    for ln in lines:
        t.feed(ln)
    return t.export()


def test_clear_weather_on_vanilla_offers_no_other_weather_or_terrain(vanilla_check):
    out = feed(vanilla_check, "Ally used Tackle!")
    assert out["weather"] is None and out["weather_may_be"] == [] and out["terrain_may_be"] == []
    assert out["source"] == "text"


def test_vanilla_sandstorm_is_known_and_not_doubted(vanilla_check):
    out = feed(vanilla_check, "A sandstorm brewed!", "Ally used Tackle!")
    assert out["weather"] == "sand" and out["weather_may_be"] == [] and out["terrain_may_be"] == []


def test_a_false_phrase_still_makes_the_weather_uncertain_but_none_does_not():
    kinds = {p.match: p for p in PHRASES if p.rom and p.kind == "weather_start"}
    m = next(iter(kinds))
    assert feed({f"field.weather_start.{m}": False}, "Ally used Tackle!")["weather_may_be"] == [kinds[m].value]
    assert feed({f"field.weather_start.{m}": None}, "Ally used Tackle!")["weather_may_be"] == []


def test_seaglass_phrase_check_is_unchanged_by_the_vanilla_branch():
    if SEAGLASS_ROM is None:
        pytest.skip("Seaglass ROM not present")
    kept = json.loads((SEAGLASS / "extracted" / "battle_text.json").read_text())["phrase_check"]
    got = read_battle_text(RomImage.from_bytes(SEAGLASS_ROM.read_bytes()), None)["phrase_check"]
    assert got == kept
    assert None not in got.values()


def _vanilla_profile(sha1: str) -> Profile:
    p = from_dict(json.loads((EMERALD / "profile.json").read_text()))
    p.symbols.pop("gBattleWeather", None)
    p.sha1 = sha1
    return p


def test_load_and_apply_seeds_gBattleWeather_from_pret():
    if not (EMERALD / "profile.json").exists():
        pytest.skip("Emerald profile absent")
    p = _vanilla_profile(EMERALD_SHA1)
    assert "gBattleWeather" in load_and_apply(p)
    s = p.symbols["gBattleWeather"]
    assert s.addr == 0x020243CC and f"pret symbols {EMERALD_SHA1}" in s.evidence


def test_load_and_apply_adds_nothing_for_a_non_pret_sha1():
    if not (EMERALD / "profile.json").exists():
        pytest.skip("Emerald profile absent")
    p = _vanilla_profile("0" * 40)
    assert load_and_apply(p) is None
    assert "gBattleWeather" not in p.symbols
