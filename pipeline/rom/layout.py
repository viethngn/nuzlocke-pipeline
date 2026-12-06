"""Struct layouts per engine family (M6): offsets and sizes of the ROM tables, chosen by `profile.layout`."""

from __future__ import annotations

import json
from dataclasses import dataclass

from pipeline.rom.engine import DATA_DIR

LAYOUT_FILES = {"expansion": "layout_expansion_1_9_3.json", "vanilla": "layout_pokeemerald.json"}


class LayoutError(Exception):
    pass


@dataclass
class LayoutSpec:
    name: str
    structs: dict[str, dict]


def load_layout(profile) -> LayoutSpec:
    f = LAYOUT_FILES.get(profile.layout)
    if f is None:
        raise LayoutError(f"no struct layout for profile.layout {profile.layout!r}; known: {sorted(LAYOUT_FILES)}")
    d = json.loads((DATA_DIR / f).read_text())
    return LayoutSpec(d["name"], d["structs"])
