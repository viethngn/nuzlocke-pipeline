"""Extract step `places`: Pokémon Centers and Marts, found by anchored scripts -> places.json.

Pokémon Center: the nurse object. Its script is a stub that calls one shared heal script near its start;
the anchor is the call target used by the most object events whose walk shows the heal sequence (a heal
field effect started and awaited with the same argument, a `incrementgamestat`, and a `special` after the
animation: HealPlayerParty). PC: the Center's PC is not an object: it is the map tile whose metatile behaviour is
MB_PC (0x83), the tile the game's field-interaction code turns into the shared PC script; every Center map (a map
with a nurse) is scanned for them. Mart: an object whose script walks to `pokemart` (script_events `shop`); one on a map with
connections (a street stall) is marked `outdoor`. Signs: every bg event script with text (kind 0-4), its
first message's first line, kept as `signs` for the place names (pipeline/world/place_names.py names a building
from the sign by its door).
"""
from __future__ import annotations

from collections import Counter

from pipeline.rom.charmap import PLACEHOLDER, decode_text, encode_text
from pipeline.rom.extract.script import FLOW_STOP, Cmd, decode_at, cmds_for, walk
from pipeline.rom.tables import _addr
from pipeline.world.behaviors import MB_PC
from pipeline.world.mapdata import read_grid
from pipeline.world.rom_image import ROM_BASE, RomError

ENTRY_CMDS = 6            # commands of an object script scanned for the call to the shared script
MIN_NURSES = 5
SIGN_TEXT_MAX = 256       # bytes read for a sign's text; its first line ends long before
PLAYER_NAME = bytes([PLACEHOLDER, 0x01])     # {PLAYER} (pokeemerald PLACEHOLDER_ID_PLAYER): its name is not in the ROM


def entry_calls(rom, script: int, cmds) -> list[int]:
    """`call` targets among the first ENTRY_CMDS commands of a script (straight line, no branching)."""
    out, addr = [], script
    for _ in range(ENTRY_CMDS):
        c = decode_at(rom, addr, cmds)
        if c is None or c.name in FLOW_STOP:
            break
        if c.name == "call":
            out.append(c.args[0])
        addr += c.length
    return out


def heal_evidence(seq: list[Cmd]) -> dict | None:
    """The heal sequence in a walked script, or None: dofieldeffect X ... waitfieldeffect X ... special S,
    plus an incrementgamestat."""
    names = [c.name for c in seq]
    if "incrementgamestat" not in names:
        return None
    for i, c in enumerate(seq):
        if c.name != "dofieldeffect":
            continue
        for j in range(i + 1, len(seq)):
            if seq[j].name == "waitfieldeffect" and seq[j].args[0] == c.args[0]:
                spec = next((s for s in seq[j + 1:] if s.name == "special"), None)
                if spec is not None:
                    gs = next(g for g in seq if g.name == "incrementgamestat")
                    return {"field_effect": c.args[0], "special": spec.args[0], "gamestat": gs.args[0]}
    return None


def pick_nurse_call(calls: dict[int, list[int]], objects_per_script: Counter, walk_fn) -> tuple[int, dict, int] | None:
    """(target, evidence, object count) of the shared heal script. `calls`: object script -> entry call
    targets; `walk_fn(target)` -> list of walked Cmds."""
    per_target: Counter = Counter()
    for sc, targets in calls.items():
        for t in set(targets):
            per_target[t] += objects_per_script[sc]
    for target, n in per_target.most_common():
        if n < MIN_NURSES:
            break
        ev = heal_evidence(walk_fn(target))
        if ev is not None:
            return target, ev, n
    return None


def find_pc_tiles(md, grid: list[int]) -> list[tuple[int, int]]:
    """(x, y) of every map tile whose metatile behaviour is MB_PC. `grid` is the layout's row-major u16 blocks."""
    out = []
    for i, v in enumerate(grid):
        if md.behavior(v & 0x3FF) == MB_PC:
            out.append((i % md.width, i // md.width))
    return out


def sign_text(rom, script: int, cmds) -> str | None:
    """The first line of the texts a script shows (`message ptr`, or msgbox's `loadword 0, ptr`), trimmed; None when
    it shows none, or when the texts it can reach start differently (a branch, e.g. on the player's gender, picks the
    text: one line would be wrong for the other branch). Control codes and the other placeholders drop out in
    decode_text; the player's name reads "Player"."""
    lines = set()
    for c in walk(rom, script, cmds).cmds:
        p = c.args[0] if c.name == "message" else c.args[1] if c.name == "loadword" and c.args[0] == 0 else None
        if p is not None and rom.contains(p):
            raw = rom.bytes_at(p, min(SIGN_TEXT_MAX, ROM_BASE + len(rom) - p))
            lines.add(" ".join(decode_text(raw.replace(PLAYER_NAME, encode_text("Player")[:-1])).split("\n")[0].split()))
    return (lines.pop() or None) if len(lines) == 1 else None


def find_places(rom, profile, maps, events: list[dict]) -> dict:
    from pipeline.world.mapdata import MAP_HEADER_SIZE, decode_map_header, map_format

    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    objs: dict[str, list] = {}
    counts: Counter = Counter()
    interior: dict[str, bool] = {}
    mdata: dict[str, object] = {}
    bad: list[str] = []
    for m in maps:
        key = f"{m.group}.{m.num}"
        try:
            md = decode_map_header(rom, rom.bytes_at(m.header_addr, MAP_HEADER_SIZE), map_format(profile))
        except RomError as e:            # one bad map pointer must not drop every other map's places
            bad.append(f"{key}: {e}")
            continue
        objs[key] = md.objects
        mdata[key] = md
        interior[key] = not md.connections
        for o in md.objects:
            if o.script:
                counts[o.script] += 1
    calls = {sc: entry_calls(rom, sc, cmds) for sc in counts}
    calls = {sc: t for sc, t in calls.items() if t}
    found = pick_nurse_call(calls, counts, lambda t: walk(rom, t, cmds, std).cmds)
    places: list[dict] = []
    info: dict = {"nurse call": None, "evidence": [], "maps skipped (unreadable header)": bad}
    names = {f"{m.group}.{m.num}": m.mapsec_name for m in maps}
    if found is not None:
        target, ev, n = found
        nurse_scripts = {sc for sc, t in calls.items() if target in t}
        for key, objects in objs.items():
            for o in objects:
                if o.script in nurse_scripts:
                    places.append({"kind": "pokemon_center", "map": key, "town": names[key],
                                   "object": {"x": o.x, "y": o.y, "local_id": o.local_id}})
        for key in sorted({p["map"] for p in places}, key=lambda k: [int(v) for v in k.split(".")]):
            md = mdata[key]
            for x, y in find_pc_tiles(md, read_grid(rom, md)):
                places.append({"kind": "pc", "map": key, "town": names[key], "tile": {"x": x, "y": y}})
        info["nurse call"] = f"0x{target:08X}"
        info["evidence"].append(
            f"nurse scripts: {len(nurse_scripts)} object scripts call 0x{target:08X} at their start "
            f"({n} object events); that script starts field effect {ev['field_effect']} and awaits it, "
            f"then calls special {ev['special']} (heal) and counts game stat {ev['gamestat']}")
    seen = set()
    outdoor = 0
    # a clerk's `when`: the paths of all its shop variants; none when any variant is free (or not read)
    when: dict = {}
    for e in events:
        if e.get("type") == "shop" and e.get("source") == "object":
            k = (e["map"], e["object_id"])
            old = when.get(k, [])
            when[k] = None if old is None or "when" not in e else old + [p for p in e["when"] if p not in old]
    for e in events:
        if e.get("type") != "shop" or e.get("source") != "object":
            continue
        k = (e["map"], e["object_id"])
        if k in seen:
            continue
        seen.add(k)
        if e["map"] not in interior:        # its header could not be read
            continue
        # a stall on a street map (a market, a merchant behind a counter) is a mart too (D-346)
        out = not interior[e["map"]]
        outdoor += out
        places.append({"kind": "mart", "map": e["map"], "town": names[e["map"]],
                       "object": {"x": e["x"], "y": e["y"], "local_id": e["object_id"]},
                       **({"when": when[k]} if when[k] else {}), **({"outdoor": True} if out else {})})
    info["marts on an outdoor map (stalls, `outdoor`)"] = outdoor
    from pipeline.world.graph import event_scripts       # graph imports this package

    signs = []
    for e in event_scripts(rom, profile, [m for m in maps if f"{m.group}.{m.num}" in mdata]):
        if e["source"] == "bg" and e["script"] and rom.contains(e["script"]):
            text = sign_text(rom, e["script"], cmds)
            if text:
                signs.append({"map": e["map"], "at": e["at"], "text": text})
    places.sort(key=lambda p: (p["kind"], [int(v) for v in p["map"].split(".")],
                               (p.get("object") or {}).get("local_id", 0), (p.get("tile") or {}).get("x", 0)))
    return {"places": places, "signs": signs, "info": info}


def step_places(ctx) -> None:
    from pipeline.rom.extract.output import write_json

    res = find_places(ctx.rom, ctx.profile, ctx.data["maps"], ctx.data.get("script_events") or [])
    write_json(ctx.rom_id, "places", {"places": res["places"], "signs": res["signs"]})
    ps = res["places"]
    centers = [p for p in ps if p["kind"] == "pokemon_center"]
    marts = [p for p in ps if p["kind"] == "mart"]
    pcs = [p for p in ps if p["kind"] == "pc"]
    ctx.report.table("places", {"pokemon centers": len(centers), "center PCs": len(pcs), "marts": len(marts),
                                "signs with text": len(res["signs"]),
                                "centers in": sorted({f"{p['town']} {p['map']}" for p in centers}),
                                **{k: v for k, v in res["info"].items() if k != "evidence"},
                                "evidence": res["info"]["evidence"] + [
                                    "PCs: map tiles whose metatile behaviour is MB_PC (0x83) on the Center maps",
                                    "marts: objects whose script reaches pokemart (script_events shop); "
                                    "`outdoor`: on a map with connections; `when`: the flag / variable / item checks every path "
                                    "to its pokemart passes (a shop open only after a story step)"]})
    if res["info"]["maps skipped (unreadable header)"]:
        ctx.report.note("places: maps skipped, their header could not be read: "
                        + "; ".join(res["info"]["maps skipped (unreadable header)"]))
    ctx.report.check("places: pokemon centers found", len(centers) >= MIN_NURSES, f"{len(centers)} centers")
    ctx.report.check("places: every center has a PC", {p["map"] for p in centers} <= {p["map"] for p in pcs},
                     f"{len(pcs)} PC tiles in {len(centers)} centers")
