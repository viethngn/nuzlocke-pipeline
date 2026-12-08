"""Struct layouts per engine family (M6): offsets and sizes of the ROM tables, chosen by `profile.layout` and, for
an expansion ROM, its engine version; the ROM's engine patch is merged in."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pipeline.rom.engine import (DATA_DIR, EXPANSION_LAYOUTS, EngineError, engine_patch, engine_version,
                                 has_engine_files, merge, profile_engine)
from pipeline.rom.identify import rhh_engine

# one file per layout family (the onboarding driver opens each); the expansion version picks from EXPANSION_LAYOUTS
LAYOUT_FILES = {"expansion": "layout_expansion_1_9_3.json", "vanilla": "layout_pokeemerald.json"}


class LayoutError(Exception):
    pass


@dataclass
class LayoutSpec:
    name: str
    structs: dict[str, dict]
    mechanics: dict = field(default_factory=dict)


def load_layout(profile) -> LayoutSpec:
    f = LAYOUT_FILES.get(profile.layout)
    if f is None:
        raise LayoutError(f"no struct layout for profile.layout {profile.layout!r}; known: {sorted(LAYOUT_FILES)}")
    if profile.layout == "expansion":
        try:
            f = EXPANSION_LAYOUTS[engine_version(profile_engine(profile)[1])]
        except EngineError as e:
            raise LayoutError(str(e)) from None
    try:
        patch = engine_patch(profile)
    except EngineError as e:
        raise LayoutError(str(e)) from None
    d = json.loads((DATA_DIR / f).read_text())
    return LayoutSpec(d["name"], merge(d["structs"], patch.get("structs", {})),
                      merge(d.get("mechanics", {}), patch.get("mechanics", {})))


def engine_of(rom_bytes: bytes) -> tuple[str, str] | None:
    """("expansion", "pokeemerald-expansion X.Y.Z") when the RHH header names a version pipeline/ has a layout for;
    None otherwise (no header, or a version without files)."""
    e = rhh_engine(rom_bytes)
    return ("expansion", e) if has_engine_files(e) else None
