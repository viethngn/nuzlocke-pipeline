"""pret symbol files (`<addr hex> <l|g> <size hex> <name>` per line) for ROMs whose SHA-1 we know.

They seed a profile's symbols at onboarding; discovery still decides for every ROM without one.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from pipeline.rom.profile import Profile, Symbol

SYMBOLS_DIR = Path(__file__).resolve().parent / "data" / "symbols"


def _parse(text: str) -> tuple[dict[str, int], dict[str, int], set[str]]:
    """name -> addr, name -> size (first line wins), and the names that repeat at another address."""
    addrs: dict[str, int] = {}
    sizes: dict[str, int] = {}
    repeated: set[str] = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 4 or parts[1] not in ("l", "g"):
            continue
        try:
            addr, size = int(parts[0], 16), int(parts[2], 16)
        except ValueError:
            continue
        name = parts[3]
        if name in addrs:
            if addrs[name] != addr:
                repeated.add(name)
            continue
        addrs[name], sizes[name] = addr, size
    return addrs, sizes, repeated


def parse_sym(text: str) -> dict[str, int]:
    return _parse(text)[0]


def sym_file_for(sha1: str) -> Path | None:
    path = SYMBOLS_DIR / f"{sha1.lower()}.sym"
    return path if path.exists() else None


def rom_symbols(rom) -> tuple[str, dict[str, int]]:
    """(SHA-1, pret symbol name -> address) of a RomImage; no symbols when no .sym file is known for its SHA-1."""
    sha1 = hashlib.sha1(rom.bytes_at(0x08000000, len(rom))).hexdigest()
    path = sym_file_for(sha1)
    return sha1, parse_sym(path.read_text()) if path else {}


def _needed_names() -> set[str]:
    from pipeline.rom.doctor import HEAP_FIELDS, TOOL_NEEDS  # lazy: doctor imports the battle modules

    names = {k[len("symbol:"):] for req, opt in TOOL_NEEDS.values() for k in req + opt if k.startswith("symbol:")}
    return names - set(HEAP_FIELDS)    # heap fields have no fixed address


def apply_symbols(profile: Profile, syms: dict[str, int], sizes: dict[str, int] | None = None,
                  repeated: set[str] = frozenset()) -> list[str]:
    """Fill the symbols the profile uses or the tools need from pret `syms`; return the names filled.

    An existing symbol is never overwritten: a matching one gains the pret evidence, a differing one is kept and
    reported as "kept <name>: ..." in the returned list. Names in `repeated` (a local symbol defined in several
    files) are skipped and reported, since pret alone cannot say which one the tools mean.
    """
    evidence = f"pret symbols {profile.sha1.lower()}"
    out: list[str] = []
    for name in sorted((set(profile.symbols) | _needed_names()) & set(syms)):
        addr = syms[name]
        if name in repeated:
            out.append(f"skipped {name}: several pret addresses, discovery decides")
            continue
        have = profile.symbols.get(name)
        if have is None:
            profile.symbols[name] = Symbol(addr=addr, size=(sizes or {}).get(name, 0), evidence=[evidence])
        elif have.addr != addr:
            out.append(f"kept {name}: profile 0x{have.addr:08X} != pret 0x{addr:08X}")
            continue
        elif evidence not in have.evidence:
            have.evidence.append(evidence)
        out.append(name)
    return out


def load_and_apply(profile: Profile) -> list[str] | None:
    """apply_symbols from the ROM's .sym file; None when there is none for its SHA-1."""
    path = sym_file_for(profile.sha1)
    if path is None:
        return None
    addrs, sizes, repeated = _parse(path.read_text())
    return apply_symbols(profile, addrs, sizes, repeated)
