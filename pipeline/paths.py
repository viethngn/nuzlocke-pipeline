from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROMS = REPO / "roms"


def rom_dir(rom_id: str) -> Path:
    return ROMS / rom_id
