"""pret symbol files (`<addr hex> <l|g> <size hex> <name>` per line) for ROMs whose SHA-1 we know.

They seed a profile's symbols at onboarding; discovery still decides for every ROM without one.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from pipeline.rom.profile import Profile, Symbol

SYMBOLS_DIR = Path(__file__).resolve().parent / "data" / "symbols"


# A local name pret repeats across files -> the size of the struct the tools read: the one copy of that size is theirs.
PRET_SIZES = {"sMenu": 12}      # struct Menu (menu.c); the other sMenu are 4-byte pointers elsewhere


def _parse(text: str) -> tuple[dict[str, int], dict[str, int], set[str]]:
    """name -> addr, name -> size (first line wins), and the names that repeat at another address. A repeated
    PRET_SIZES name with exactly one copy of its size takes that copy and is not repeated."""
    addrs: dict[str, int] = {}
    sizes: dict[str, int] = {}
    repeated: set[str] = set()
    sized: dict[str, set[int]] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 4 or parts[1] not in ("l", "g"):
            continue
        try:
            addr, size = int(parts[0], 16), int(parts[2], 16)
        except ValueError:
            continue
        name = parts[3]
        if PRET_SIZES.get(name) == size:
            sized.setdefault(name, set()).add(addr)
        if name in addrs:
            if addrs[name] != addr:
                repeated.add(name)
            continue
        addrs[name], sizes[name] = addr, size
    for name in repeated & {n for n, a in sized.items() if len(a) == 1}:
        addrs[name], sizes[name] = next(iter(sized[name])), PRET_SIZES[name]
        repeated.discard(name)
    return addrs, sizes, repeated


def parse_sym(text: str) -> dict[str, int]:
    return _parse(text)[0]


def sym_file_for(sha1: str) -> Path | None:
    path = SYMBOLS_DIR / f"{sha1.lower()}.sym"
    return path if path.exists() else None


# profile name -> vanilla pret name, where the tools' name differs from pret's
PRET_ALIASES = {"gTextPrinters": "sTextPrinters", "sStartMenuActions": "sCurrentStartMenuActions",
                "sBoxCursorPosition": "sCursorPosition", "sBoxCursorArea": "sCursorArea"}


@lru_cache(maxsize=4)
def _all_addrs(path: Path) -> dict[str, frozenset[int]]:
    """name -> every address pret gives it (a local name can repeat across files)."""
    out: dict[str, set[int]] = {}
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[1] in ("l", "g"):
            try:
                out.setdefault(parts[3], set()).add(int(parts[0], 16))
            except ValueError:
                pass
    return {k: frozenset(v) for k, v in out.items()}


def pret_addrs(sha1: str, name: str) -> tuple[str, frozenset[int]]:
    """(pret name, its addresses) for the profile symbol ``name`` on the ROM ``sha1``; no addresses when no .sym is known."""
    pret = PRET_ALIASES.get(name, name)
    path = sym_file_for(sha1) if sha1 else None
    return pret, (_all_addrs(path).get(pret, frozenset()) if path else frozenset())


GUIDE_FILE = "guide.sym"   # roms/<rom-id>/guide.sym: symbols built from the hack's source, near but not exact (D-545)
GUIDE_NEAR = 0x100


@lru_cache(maxsize=8)
def guide_file_for(sha1: str) -> Path | None:
    """roms/<rom-id>/guide.sym of the ROM dir whose profile has this SHA-1; None when there is none."""
    import json

    from pipeline import paths
    for d in sorted(paths.ROMS.glob(f"*/{GUIDE_FILE}")):
        try:
            if json.loads((d.parent / "profile.json").read_text()).get("sha1", "").lower() == sha1.lower():
                return d
        except (OSError, ValueError):
            continue
    return None


def guide_tiebreak(sha1: str, name: str, cands) -> tuple[int, str] | None:
    """(address, evidence) when one of several ``cands`` lies within GUIDE_NEAR of the guide address for ``name`` and
    every other candidate is farther than that by more than GUIDE_NEAR; else None. A guide is a hint, not a symbol."""
    cands = list(cands)
    path = guide_file_for(sha1) if sha1 and len(cands) > 1 else None
    guides = _all_addrs(path).get(PRET_ALIASES.get(name, name), frozenset()) if path else frozenset()
    if not guides:
        return None
    dist = sorted((min(abs(a - g) for g in guides), a) for a in cands)
    (d0, a0), (d1, _) = dist[0], dist[1]
    if d0 <= GUIDE_NEAR and d1 > d0 + GUIDE_NEAR:
        g = min(guides, key=lambda g: abs(a0 - g))
        return a0, (f"guide address {path.parent.name}/{GUIDE_FILE} {name} 0x{g:08X} (built from source, not exact): "
                    f"0x{a0:08X} is {d0:#x} from it, the next candidate {d1:#x}")
    return None


def pret_tiebreak(sha1: str, name: str, cands) -> tuple[int, str] | None:
    """Tie-break only: (address, evidence) when ``cands`` holds several addresses and exactly one is pret's for ``name``;
    without such a pret hit, the ROM's guide addresses (``guide_tiebreak``)."""
    cands = list(cands)
    if len(cands) < 2:
        return None
    pret, addrs = pret_addrs(sha1, name)
    hit = [a for a in cands if a in addrs]
    return (hit[0], f"pret symbols {sha1.lower()}: {pret}") if len(hit) == 1 else guide_tiebreak(sha1, name, cands)


def rom_symbols(rom) -> tuple[str, dict[str, int]]:
    """(SHA-1, pret symbol name -> address) of a RomImage; no symbols when no .sym file is known for its SHA-1."""
    sha1 = hashlib.sha1(rom.bytes_at(0x08000000, len(rom))).hexdigest()
    path = sym_file_for(sha1)
    return sha1, parse_sym(path.read_text()) if path else {}


def _needed_names() -> set[str]:
    from pipeline.rom.doctor import HEAP_FIELDS, TOOL_NEEDS  # lazy: doctor imports the battle modules

    names = {k[len("symbol:"):] for req, opt in TOOL_NEEDS.values() for k in req + opt if k.startswith("symbol:")}
    # gBattleWeather: no tool requires it (the text is the fallback), but weather_from_ram reads it when the profile has it
    return names - set(HEAP_FIELDS) | {"gBattleWeather"}    # heap fields have no fixed address


def apply_symbols(profile: Profile, syms: dict[str, int], sizes: dict[str, int] | None = None,
                  repeated: set[str] = frozenset()) -> list[str]:
    """Fill the symbols the profile uses or the tools need from pret `syms`; return the names filled.

    An existing symbol is never overwritten: a matching one gains the pret evidence, a differing one is kept and
    reported as "kept <name>: ..." in the returned list. PRET_ALIASES maps a tools' name to pret's. Names in `repeated` (a local symbol defined in several
    files) are skipped and reported, since pret alone cannot say which one the tools mean.
    """
    evidence = f"pret symbols {profile.sha1.lower()}"
    out: list[str] = []
    for name in sorted(n for n in set(profile.symbols) | _needed_names() if PRET_ALIASES.get(n, n) in syms):
        pret = PRET_ALIASES.get(name, name)
        addr = syms[pret]
        if pret in repeated:
            out.append(f"skipped {name}: several pret addresses, discovery decides")
            continue
        have = profile.symbols.get(name)
        if have is None:
            profile.symbols[name] = Symbol(addr=addr, size=(sizes or {}).get(pret, 0), evidence=[evidence])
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
