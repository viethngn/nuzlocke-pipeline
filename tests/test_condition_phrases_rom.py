"""Re-checks every conditions phrase marked as confirmed against the Seaglass ROM bytes."""
from pathlib import Path

import pytest

from pipeline.battle.condition_phrases import ALL, DRAGGED_IN, LOAF, RECHARGE, SWITCH_IN, SWITCH_OUT
from pipeline.rom.charmap import encode_text

ROM = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("seaglass-*/rom/*.gba")), None)


@pytest.mark.skipif(ROM is None, reason="Seaglass ROM not present")
def test_confirmed_condition_phrases_are_in_the_rom():
    rom = ROM.read_bytes()
    frags = [p.rom for p in ALL if p.rom] + [r for _, _, r in SWITCH_IN + SWITCH_OUT if r]
    frags += [DRAGGED_IN[1], LOAF[1], RECHARGE[1]]
    missing = [f for f in frags if encode_text(f.replace("\\n", "\n"))[:-1] not in rom]
    assert missing == []
