"""Struct layouts per engine family (M6): offsets and sizes of the ROM tables, chosen by `profile.layout` and, for
an expansion ROM, its engine version; the ROM's engine patch is merged in."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pipeline.rom.engine import DATA_DIR, EngineError, _layout_engine, _version, engine_patch, merge

LAYOUT_FILES = {"expansion": "layout_expansion_{v}.json", "vanilla": "layout_pokeemerald.json"}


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
    if "{v}" in f:
        try:
            f = f.format(v=_version(_layout_engine(profile)[1]))
        except EngineError as e:
            raise LayoutError(str(e)) from None
    d, patch = json.loads((DATA_DIR / f).read_text()), engine_patch(profile)
    return LayoutSpec(d["name"], merge(d["structs"], patch.get("structs", {})),
                      merge(d.get("mechanics", {}), patch.get("mechanics", {})))
