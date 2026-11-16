"""Re-checks every FieldTracker phrase marked as confirmed against the Seaglass ROM bytes."""
from pathlib import Path

import pytest

from pipeline.battle.field import PHRASES
from pipeline.rom.charmap import encode_text

ROM = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("seaglass-*/rom/*.gba")), None)


@pytest.mark.skipif(ROM is None, reason="Seaglass ROM not present")
def test_confirmed_phrases_are_in_the_rom():
    rom = ROM.read_bytes()
    missing = [p.rom for p in PHRASES
               if p.rom is not None and encode_text(p.rom.replace("\\n", "\n"))[:-1] not in rom]
    assert missing == []
