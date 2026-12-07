from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

KNOWN_ROMS: dict[str, str] = {
    "b9f4d332d30fc88c379f9e037f9eae3b2755ead4": "seaglass-3.0-b9f4d332",
    "f3ae088181bf583e55daf962a92bb46f4f1d07b7": "emerald-us-f3ae0881",
}

_BASE_BY_CODE = {
    "AXVE": "RS",
    "AXPE": "RS",
    "BPEE": "E",
    "BPRE": "FRLG",
    "BPGE": "FRLG",
}


@dataclass(frozen=True)
class RomInfo:
    sha1: str
    size: int
    title: str
    game_code: str
    base_guess: str
    engine: str | None = None


def rhh_engine(data: bytes) -> str | None:
    """The expansion version in the RHH ROM header (src/rom_header_rhh.c: magic "RHHEXP", then major, minor, patch
    bytes), linked right after the GF header; found by its magic. None on a ROM without it (vanilla)."""
    i = data.find(b"RHHEXP", 0, 0x1000)
    return None if i < 0 or len(data) < i + 9 else "pokeemerald-expansion {}.{}.{}".format(*data[i + 6:i + 9])


def identify(path: Path) -> RomInfo:
    data = Path(path).read_bytes()
    title = data[0xA0:0xAC].rstrip(b"\x00 ").decode("ascii", errors="replace")
    game_code = data[0xAC:0xB0].decode("ascii", errors="replace")
    return RomInfo(
        sha1=hashlib.sha1(data).hexdigest(),
        size=len(data),
        title=title,
        game_code=game_code,
        base_guess=_BASE_BY_CODE.get(game_code, "unknown"),
        engine=rhh_engine(data),
    )


def known_rom_id(sha1: str) -> str | None:
    return KNOWN_ROMS.get(sha1.lower())
