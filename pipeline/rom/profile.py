from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.paths import rom_dir

PROFILES_DIR = Path(__file__).resolve().parent / "profiles"


class ProfileError(Exception):
    pass


@dataclass
class Symbol:
    addr: int
    size: int
    evidence: list[str] = field(default_factory=list)
    mask: int | None = None        # a flag bit inside the byte(s) at addr (e.g. gMain.inBattle); None: the whole value


@dataclass
class Profile:
    rom_id: str
    sha1: str
    base: str
    layout: str
    symbols: dict[str, Symbol] = field(default_factory=dict)
    mode_signatures: dict[str, int] = field(default_factory=dict)
    fingerprint: dict = field(default_factory=dict)
    hack_features: dict = field(default_factory=dict)
    rom_tables: dict = field(default_factory=dict)
    layouts: dict = field(default_factory=dict)
    battle_signatures: dict = field(default_factory=dict)
    mechanics: dict = field(default_factory=dict)
    verified: bool = False
    area_order: dict = field(default_factory=dict)


def make_fingerprint(rom_path: Path, offset: int = 0x100000) -> dict:
    with open(rom_path, "rb") as f:
        f.seek(offset)
        chunk = f.read(64)
    return {"offset": offset, "hex": chunk.hex()}


def to_dict(p: Profile) -> dict:
    d = {
        "rom_id": p.rom_id,
        "sha1": p.sha1,
        "base": p.base,
        "layout": p.layout,
        "verified": p.verified,
        "fingerprint": p.fingerprint,
        "mode_signatures": p.mode_signatures,
        "hack_features": p.hack_features,
        "rom_tables": p.rom_tables,
        "layouts": p.layouts,
        "battle_signatures": p.battle_signatures,
        "mechanics": p.mechanics,
        "symbols": {
            n: {"addr": f"0x{s.addr:08X}", "size": s.size, "evidence": list(s.evidence),
                **({"mask": f"0x{s.mask:02X}"} if s.mask is not None else {})}
            for n, s in p.symbols.items()
        },
    }
    if p.area_order:
        d["area_order"] = p.area_order
    return d


def from_dict(d: dict) -> Profile:
    return Profile(
        rom_id=d["rom_id"],
        sha1=d["sha1"],
        base=d["base"],
        layout=d["layout"],
        symbols={
            n: Symbol(
                addr=int(s["addr"], 16) if isinstance(s["addr"], str) else int(s["addr"]),
                size=int(s["size"]),
                evidence=list(s.get("evidence", [])),
                mask=int(s["mask"], 16) if isinstance(s.get("mask"), str) else s.get("mask"),
            )
            for n, s in d.get("symbols", {}).items()
        },
        mode_signatures=dict(d.get("mode_signatures", {})),
        fingerprint=dict(d.get("fingerprint", {})),
        hack_features=dict(d.get("hack_features", {})),
        rom_tables=dict(d.get("rom_tables", {})),
        layouts=dict(d.get("layouts", {})),
        battle_signatures=dict(d.get("battle_signatures", {})),
        mechanics=dict(d.get("mechanics", {})),
        verified=bool(d.get("verified", False)),
        area_order=dict(d.get("area_order", {})),
    )


def _write(p: Profile, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(to_dict(p), indent=2) + "\n")
    os.replace(tmp, path)  # a kill mid-write leaves the old profile intact


def load_profile(rom_id: str) -> Profile:
    path = rom_dir(rom_id) / "profile.json"
    if not path.exists():
        raise ProfileError(f"no profile for {rom_id} at {path}")
    try:
        return from_dict(json.loads(path.read_text()))
    except (ValueError, KeyError, TypeError) as e:
        raise ProfileError(f"{path} is corrupt or incomplete ({type(e).__name__}: {e})") from e


def load_anchors(rom_id: str) -> dict:
    """roms/<id>/anchors.json: per-ROM finder anchors (names the ROM spells), {} when absent (the finders' defaults)."""
    path = rom_dir(rom_id) / "anchors.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save_profile(p: Profile) -> None:
    _write(p, rom_dir(p.rom_id) / "profile.json")


def load_reference(name: str) -> Profile:
    path = PROFILES_DIR / f"{name}.json"
    if not path.exists():
        raise ProfileError(f"no reference profile {name!r}")
    return from_dict(json.loads(path.read_text()))


def require(p: Profile | None, name: str) -> Symbol:
    if p is None:
        raise ProfileError("profile not loaded")
    sym = p.symbols.get(name)
    if sym is None or not sym.evidence:
        raise ProfileError(f"symbol {name} not verified")
    return sym
