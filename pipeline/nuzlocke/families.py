"""Evolution families: every species maps to the root of its evolution component."""
from __future__ import annotations

import json
from pathlib import Path

from pipeline.rom.evo_methods import EVO_LEVEL_SHEDINJA


def families(evolutions: dict[int, list[dict]], shedinja_separate: bool = False) -> dict[int, int]:
    """species -> family id. A family is a connected component of the evolution graph; its id is
    the member with no incoming edge (lowest such id if several), not the lowest id (Seaglass ids
    are not dex-ordered). With `shedinja_separate` the Nincada->Shedinja edge (EVO_LEVEL_SHEDINJA)
    is dropped so Shedinja is its own family."""
    edges: list[tuple[int, int]] = []
    nodes: set[int] = set(evolutions)
    for src, evos in evolutions.items():
        for e in evos:
            if shedinja_separate and e["method"] == EVO_LEVEL_SHEDINJA:
                continue
            if e["target"] and e["target"] != src:
                edges.append((src, e["target"]))
                nodes.add(e["target"])
    parent = {n: n for n in nodes}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        parent[find(a)] = find(b)
    incoming = {b for _, b in edges}
    comps: dict[int, list[int]] = {}
    for n in nodes:
        comps.setdefault(find(n), []).append(n)
    out: dict[int, int] = {}
    for members in comps.values():
        roots = [m for m in members if m not in incoming]
        root = min(roots) if roots else min(members)
        for m in members:
            out[m] = root
    return out


def load_families(extracted_dir) -> dict[int, int]:
    """species id -> family id, read from extracted/species.json."""
    data = json.loads((Path(extracted_dir) / "species.json").read_text())
    return {int(k): int(v["family"]) for k, v in data.items()}
