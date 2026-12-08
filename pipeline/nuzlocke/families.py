"""Evolution families: every species maps to the root of its evolution component."""
from __future__ import annotations

from pipeline.rom.evo_methods import EVO_LEVEL_SHEDINJA

# species.json method names of the Shedinja edge: 1.9.3 / pret EVO_LEVEL_SHEDINJA, 1.15.2 EVO_SPLIT_FROM_EVO ("a clone
# is generated and evolved when another evolution happens", exp1152 include/constants/pokemon.h:341)
_SPLIT = ("LEVEL_SHEDINJA", "SPLIT_FROM_EVO")


def _split(e: dict) -> bool:
    """The Nincada->Shedinja kind of edge: by `method_name` when the record has one (species.json), else the 1.9.3 id."""
    return e["method_name"] in _SPLIT if "method_name" in e else e["method"] == EVO_LEVEL_SHEDINJA


def families(evolutions: dict[int, list[dict]], shedinja_separate: bool = False,
             names: dict[int, str] | None = None) -> dict[int, int]:
    """species -> family id. A family is a connected component of the evolution graph; its id is
    the member with no incoming edge (lowest such id if several), not the lowest id (Seaglass ids
    are not dex-ordered). With `shedinja_separate` the Nincada->Shedinja edge (EVO_LEVEL_SHEDINJA)
    is dropped so Shedinja is its own family. With `names`, species sharing a name (case-insensitive,
    stripped) are unioned too, so forms without evolution links join their species' family; a species
    whose name-twin has an incoming edge does not count as a root."""
    edges: list[tuple[int, int]] = []
    nodes: set[int] = set(evolutions)
    nodes.update(names or {})
    for src, evos in evolutions.items():
        for e in evos:
            if shedinja_separate and _split(e):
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
    if names:
        by_name: dict[str, list[int]] = {}
        for n in sorted(nodes):
            if n in names and names[n].strip():
                by_name.setdefault(names[n].strip().lower(), []).append(n)
        for group in by_name.values():
            for other in group[1:]:
                parent[find(other)] = find(group[0])
            if incoming.intersection(group):
                incoming.update(group)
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


def shedinja_species(species: dict) -> frozenset[int]:
    """The targets of EVO_LEVEL_SHEDINJA in species.json-shaped data: the species CreateShedinja makes as a copy of
    the evolving mon (same personality), so it needs its own id (see ledger.mon_key)."""
    return frozenset(e["target"] for v in species.values() for e in v.get("evolutions") or []
                     if _split(e))
