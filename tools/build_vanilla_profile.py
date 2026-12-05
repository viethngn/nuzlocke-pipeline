"""Build the vanilla Emerald reference profile from pret's .sym file.

Run: uv run python tools/build_vanilla_profile.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from pipeline.rom.identify import identify  # noqa: E402
from pipeline.rom.profile import (  # noqa: E402
    PROFILES_DIR,
    Profile,
    Symbol,
    _write,
    make_fingerprint,
)

ROM_ID = "emerald-us-f3ae0881"
SYM_URL = "https://raw.githubusercontent.com/pret/pokeemerald/symbols/pokeemerald.sym"
EVIDENCE = ["pret/pokeemerald symbols branch"]
WANTED = [
    "gPlayerParty", "gPlayerPartyCount", "gEnemyParty", "gSaveBlock1Ptr",
    "gSaveBlock2Ptr", "gMain", "gBattleTypeFlags", "gObjectEvents",
    "gMapHeader", "gBackupMapLayout",
]
# (offset, size) from pokeemerald include/global.h
SAVEBLOCK = {
    "sb1.pos": (0x0, 4),
    "sb1.location": (0x4, 8),
    "sb2.playerName": (0x0, 8),
    "sb2.playerTrainerId": (0xA, 4),
}


def main() -> None:
    cache = os.environ.get("NUZ_CACHE")
    tmp = None
    if cache:
        Path(cache).mkdir(parents=True, exist_ok=True)
        workdir = Path(cache)
    else:
        tmp = tempfile.TemporaryDirectory()
        workdir = Path(tmp.name)
    sym_path = workdir / "pokeemerald.sym"
    if not sym_path.exists():
        urllib.request.urlretrieve(SYM_URL, sym_path)
    found: dict[str, tuple[int, int]] = {}
    for line in sym_path.read_text().splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[3] in WANTED:
            found[parts[3]] = (int(parts[0], 16), int(parts[2], 16))
    if tmp:
        tmp.cleanup()
    missing = [w for w in WANTED if w not in found]
    if missing:
        raise SystemExit(f"missing symbols: {missing}")

    rom = next((REPO / "roms" / ROM_ID / "rom").glob("*.gba"))
    info = identify(rom)
    symbols = {n: Symbol(*found[n], list(EVIDENCE)) for n in WANTED}
    for n, (off, size) in SAVEBLOCK.items():
        symbols[n] = Symbol(off, size, ["pret/pokeemerald include/global.h"])
    p = Profile(
        rom_id=ROM_ID, sha1=info.sha1, base="pokeemerald", layout="vanilla",
        symbols=symbols, mode_signatures={}, fingerprint=make_fingerprint(rom),
        hack_features={}, verified=True,
        mechanics={"gen": 3, "overrides": {}, "evidence": [
            "vanilla pokeemerald (pret decomp): Gen 3 battle engine, type-based physical/special split, 2x critical hits"]},
    )
    _write(p, PROFILES_DIR / "BPEE_vanilla.json")
    _write(p, REPO / "roms" / ROM_ID / "profile.json")
    for n, s in symbols.items():
        print(f"{n}: 0x{s.addr:08X} size {s.size}")


if __name__ == "__main__":
    main()
