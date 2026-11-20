"""Map names a player can tell apart: an indoor map gets a name derived from what the extract already knows,
never an invented one (a ROM image has no per-map names, only the region-map section names every map of a
town shares).

Sources, in order: the building kind (a boss trainer of kind gym / elite_four / champion on the map, bosses.json;
a nurse heal script or a mart script on the map, places.json), then the door it is entered by (a warp from the
town's street map, world_graph.json), then the map it is entered from (an inner room). Each derived name says what
and where ("Rustboro City: Gym", "Rustboro City: building (door at 26,19)") and carries `derived: True` and its
`basis`. Every other map keeps its section name. Missing files leave the section names as they are.
"""
from __future__ import annotations

import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

BOSS_KINDS = {"gym": "Gym", "elite_four": "Elite Four room ({name})", "champion": "Champion room ({name})"}
PLACE_KINDS = {"pokemon_center": "Pokémon Center", "mart": "Mart"}
HUB_MIN = 3        # a town map with no map connections (Sootopolis) is the one whose warps lead into 3+ maps of its town


def derive(maps: list[dict], graph: dict | None = None, places: list[dict] | None = None,
           bosses: list[dict] | None = None) -> dict[str, dict]:
    """{"g.n": {name, town, derived, basis?}} for every map in maps.json."""
    town = {f"{m['group']}.{m['num']}": m.get("mapsec_name") or "" for m in maps}
    out = {k: {"name": t, "town": t, "derived": False} for k, t in town.items()}
    if not graph:
        return out
    outdoor, into, entries = set(), defaultdict(set), defaultdict(list)
    for e in graph.get("edges") or []:
        src, dst = e["from"].split(":")[0], e["to"].split(":")[0]
        if e["kind"] == "connection":
            outdoor |= {src, dst}
        elif e["kind"] == "warp" and src != dst:
            into[src].add(dst)
            entries[dst].append((src, tuple(e["at"])))
    street = outdoor | {k for k, ds in into.items()
                        if k not in outdoor and len({d for d in ds if town.get(d) == town.get(k)}) >= HUB_MIN}

    def door(k):
        """(x, y) of the lowest door tile into map k from its town's street, or None."""
        tiles = [at for src, at in entries.get(k, ()) if src in street and town.get(src) == town[k]]
        return min(tiles) if tiles else None

    def name(k, what):
        return f"{town[k]}: {what}" if town[k] else what

    kind: dict[str, tuple[str, str]] = {}
    for b in bosses or []:
        if b.get("kind") in BOSS_KINDS:
            for k in b.get("maps") or []:
                kind.setdefault(k, (BOSS_KINDS[b["kind"]].format(name=b.get("name")), f"boss trainer {b.get('id')}"))
    for p in places or []:
        if p.get("kind") in PLACE_KINDS:
            kind.setdefault(p["map"], (PLACE_KINDS[p["kind"]], f"{p['kind']} script on the map (places.json)"))
    new: dict[str, dict] = {}
    for k in town:
        if k in street:
            continue
        if k in kind:
            new[k] = {"name": name(k, kind[k][0]), "basis": kind[k][1]}
        elif (d := door(k)) is not None:
            new[k] = {"name": name(k, f"building (door at {d[0]},{d[1]})"),
                      "basis": f"entered by a warp from the street at {d[0]},{d[1]}"}
    by_name = defaultdict(list)
    for k, v in new.items():
        by_name[v["name"]].append(k)
    for ks in by_name.values():        # two Marts in one town: say which door, or which map
        if len(ks) > 1:
            for k in ks:
                d = door(k)
                new[k]["name"] += f" (door at {d[0]},{d[1]})" if d else f" (map {k})"
    changed = True
    while changed:                     # inner rooms: entered only from a named map of the same town
        changed = False
        for k in sorted(town, key=lambda s: [int(v) for v in s.split(".")]):
            if k in street or k in new:
                continue
            parents = sorted(s for s, _ in entries.get(k, ()) if s in new and town.get(s) == town[k])
            if parents:
                root = new[parents[0]].get("root", new[parents[0]]["name"])
                new[k] = {"name": f"{root}, inner map {k}", "root": root,
                          "basis": f"entered by a warp from map {parents[0]}"}
                changed = True
    for k, v in new.items():
        out[k] = {"name": v["name"], "town": town[k], "derived": True, "basis": v["basis"]}
    return out


def _json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=4)
def _load(d: str, stamp: tuple) -> dict[str, dict]:
    p = Path(d)
    return derive(_json(p / "maps.json") or [], _json(p / "world_graph.json"),
                  (_json(p / "places.json") or {}).get("places"), (_json(p / "bosses.json") or {}).get("bosses"))


def load(extracted_dir) -> dict[str, dict]:
    """derive() over an extracted/ dir, cached until one of its files changes."""
    p = Path(extracted_dir)
    stamp = tuple((p / f).stat().st_mtime_ns if (p / f).exists() else 0
                  for f in ("maps.json", "world_graph.json", "places.json", "bosses.json"))
    return _load(str(p), stamp)
