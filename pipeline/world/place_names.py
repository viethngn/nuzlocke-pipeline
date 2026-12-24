"""Map names a player can tell apart: an indoor map gets a name derived from what the extract already knows,
never an invented one (a ROM image has no per-map names, only the region-map section names every map of a
town shares).

Sources, in order: the building kind (a boss trainer of kind gym / elite_four / champion on the map, bosses.json;
a nurse heal script or a mart script on the map, places.json), then the door it is entered by (a warp from the
town's street map, world_graph.json) with the sign beside that door when there is one (places.json `signs`), then the
map it is entered from (an inner room). Each derived name says what and where ("Rustboro City: Gym", "Rustboro City:
Devon Corp.", "Rustboro City: building (door at 26,19)") and carries `derived: True` and its `basis`. Every other map
keeps its section name. Missing files leave the section names as they are.
"""
from __future__ import annotations

import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from pipeline.names import norm_words

BOSS_KINDS = {"gym": "Gym", "elite_four": "Elite Four room ({name})", "champion": "Champion room ({name})"}
PLACE_KINDS = {"pokemon_center": "Pokémon Center", "mart": "Mart"}
HUB_MIN = 3        # a town map with no map connections (Sootopolis) is the one whose warps lead into 3+ maps of its town
# a sign names the door nearest it (any tile of a two-wide door) within this many tiles on each axis, when no other
# building's door is as near (a tie names none); a town or route sign is left out by its name (sign_name)
SIGN_REACH = 6
SIGN_WORDS = 4     # a name is a few words; a longer first line is a sentence
SENTENCE_MARKS = set("!?,;:\"“”↑↓←→")     # an arrow points at another place


def sign_name(text: str, sections: set[str]) -> str | None:
    """A sign's first line as a building name, or None when it does not read like one: more than SIGN_WORDS words, a
    sentence mark, quote or arrow, a lower-case start (the rest of a sentence), an undecodable character, or a map section's
    name (a town or route sign), or one that names a section past its start (a direction: "TO ROUTE 105"; "<Town>
    Game Corner" stays). A word in capitals is title-cased ("POKéMON" -> "Pokémon"); other words stay."""
    words = text.split()
    line = " ".join(words)
    if (not line or len(words) > SIGN_WORDS or SENTENCE_MARKS & set(line) or "\ufffd" in line or line[0].islower()
            or norm_words(line) in sections):
        return None
    n = f" {norm_words(line)} "
    if any(f" {sec} " in n and not n.startswith(f" {sec} ") for sec in sections):
        return None
    return " ".join(w[0] + w[1:].lower() if not any(c.isascii() and c.islower() for c in w) else w for w in words)


def derive(maps: list[dict], graph: dict | None = None, places: list[dict] | None = None,
           bosses: list[dict] | None = None, signs: list[dict] | None = None) -> dict[str, dict]:
    """{"g.n": {name, town, derived, basis?, root?}} for every map in maps.json (root: an inner map's building name)."""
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

    def door_on(k):
        """((x, y), street map) of the lowest door tile into map k from its town's street, or None."""
        tiles = [(at, src) for src, at in entries.get(k, ()) if src in street and town.get(src) == town[k]]
        return min(tiles) if tiles else None

    def door(k):
        d = door_on(k)
        return d[0] if d else None

    def door_tiles(k):
        return [at for src, at in entries.get(k, ()) if src == doors[k][1]]

    doors = {k: d for k in town if k not in street and (d := door_on(k))}
    sections = {norm_words(t) for t in town.values() if t}
    signed: dict[str, tuple] = {}      # map -> (distance, sign tile, name): the nearest sign of the door it is nearest
    for sg in signs or []:
        at = tuple(sg["at"])
        by = sorted((min(max(abs(t[0] - at[0]), abs(t[1] - at[1])) for t in door_tiles(k)), k)
                    for k, (d, src) in doors.items() if src == sg["map"])
        by = [b for b in by if b[0] <= SIGN_REACH]
        if not by or (len(by) > 1 and by[1][0] == by[0][0]) or (nm := sign_name(sg.get("text") or "", sections)) is None:
            continue
        k = by[0][1]
        d = doors[k][0]
        cand = (abs(d[0] - at[0]) + abs(d[1] - at[1]), at, nm)
        signed[k] = min(signed.get(k, cand), cand)

    def name(k, what):
        return f"{town[k]}: {what}" if town[k] else what

    kind: dict[str, tuple[str, str]] = {}
    for b in bosses or []:
        if b.get("kind") in BOSS_KINDS:
            for k in b.get("maps") or []:
                kind.setdefault(k, (BOSS_KINDS[b["kind"]].format(name=b.get("name")), f"boss trainer {b.get('id')}"))
    has = defaultdict(set)
    for p in places or []:
        if p.get("kind") in PLACE_KINDS:
            has[p["map"]].add(p["kind"])
    for k, ks in has.items():          # a nurse and a clerk on one map (a League lobby) name both
        ks = [x for x in PLACE_KINDS if x in ks]
        kind.setdefault(k, (" and ".join(PLACE_KINDS[x] for x in ks), f"{' and '.join(ks)} script on the map (places.json)"))
    new: dict[str, dict] = {}
    for k in town:
        if k in street:
            continue
        if k in kind:
            new[k] = {"name": name(k, kind[k][0]), "basis": kind[k][1]}
        elif k in signed:
            _, at, nm = signed[k]
            new[k] = {"name": name(k, nm), "basis": f"sign at {at[0]},{at[1]}"}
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
        out[k] = {"name": v["name"], "town": town[k], "derived": True, "basis": v["basis"],
                  **({"root": v["root"]} if "root" in v else {})}     # root: an inner map's building
    return out


def _json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=4)
def _load(d: str, stamp: tuple) -> dict[str, dict]:
    p = Path(d)
    places = _json(p / "places.json") or {}
    return derive(_json(p / "maps.json") or [], _json(p / "world_graph.json"), places.get("places"),
                  (_json(p / "bosses.json") or {}).get("bosses"), places.get("signs"))


def load(extracted_dir) -> dict[str, dict]:
    """derive() over an extracted/ dir, cached until one of its files changes."""
    p = Path(extracted_dir)
    stamp = tuple((p / f).stat().st_mtime_ns if (p / f).exists() else 0
                  for f in ("maps.json", "world_graph.json", "places.json", "bosses.json"))
    return _load(str(p), stamp)
