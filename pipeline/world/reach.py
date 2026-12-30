"""Reach-based area order and method opening, from the world graph (D-089, M5c-2 spec).

Segment s means s badges are owned. At segment s a field move is usable when its badge number is at
most s and its HM item is obtainable in a map reachable at a segment at most s. Reachability is a
walk over the world graph from the start nodes through the open gates; `ledge` edges, free
water-to-land steps, `flag_clear` edges (story flags the map data cannot show) and `item_ball` edges (a ball can
always be picked up) count as open; the free pass closes `flag_clear` only.

An area's `first_segment_reach` is the first segment at which any node on its maps is reachable.
A method's `opens_segment_reach` is the first segment at which it can be used there: land, cave and
hidden from the area's first reach; water from the first water node of the area's maps that is reached;
rock smash and the rods from the area's first reach, but not before the move is usable / the rod is
obtainable. Where no path exists even with every gate open, the level estimate of D-085/D-088 stays.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field

MACH_BIKE = "Mach Bike"
# graph gate -> the field move it needs (gates not listed here are open: ledge, flag_clear:<n>, item_ball:<n>, null;
# item:<id> opens from the segment the item is obtainable, as an HM item does)
GATE_MOVE = {"surf": "Surf", "cut": "Cut", "rock_smash": "Rock Smash", "strength": "Strength",
             "waterfall": "Waterfall", "whirlpool": "Whirlpool", "dive": "Dive", "mach": MACH_BIKE, "acro": "the Acro Bike", "bike": "a bike"}
# the Mach Bike opens `mach` from where it is obtainable (D-207); no item opens "the Acro Bike" (not ridden) nor an old
# graph's "a bike": closed
ITEM_SOURCES = ("gift_item", "item_ball")
BIKE_WAYS = {"mach": "a Mach Bike way (cracked floors or a muddy slope up)",
             "acro": "an Acro Bike way (the tools ride only the Mach Bike)",
             "bike": "a bike way (from a graph extracted before the Mach Bike was ridden: re-extract)"}


@dataclass
class Reach:
    node_seg: dict[str, int] = field(default_factory=dict)       # node id -> first segment reachable
    map_seg: dict[str, int] = field(default_factory=dict)        # map key -> first segment any node is reachable
    item_seg: dict[int, int] = field(default_factory=dict)       # item id -> first segment obtainable
    usable_seg: dict[str, int | None] = field(default_factory=dict)   # field move -> first segment usable
    moves_without_item: list[str] = field(default_factory=list)  # moves with a gate but no HM item found
    node_need: dict[str, frozenset] = field(default_factory=dict)   # node id -> moves every way found into it needs


def _item_sources(events: list[dict]):
    """(item id, map) for every place the scripts give or sell an item."""
    for e in events:
        if e.get("forbidden"):
            continue
        if e["type"] in ITEM_SOURCES and e.get("item") is not None:
            yield e["item"], e["map"]
        elif e["type"] == "shop":
            for i in e.get("items", []):
                if i.get("item") is not None:
                    yield i["item"], e["map"]


def compute_reach(graph, events: list[dict], segments: list[dict], seeds: set[str],
                  hm_badge: dict[str, int], story: bool = True, script_warps: bool = True,
                  flag_setters: dict | None = None, unknown_open: bool = False,
                  open_edges: set | None = None) -> Reach:
    """`story` False = the free pass: `script_warp` ("story") and `flag_clear` edges are closed, except a script warp
    whose `checks` are only flags, each set by a script (`flag_setters`, flag_setters.json) on a map reachable by then:
    it opens from that segment (need `flag:<n>`). `script_warps` False closes only the script warps (ferries, ticket
    boats: their scripts carry no gate the graph can read), not a ride with no hide flag, variable or check.
    With `flag_setters`, a story edge with `hide_flag` (offered by an object hidden while the flag is set) needs that
    object shown: it opens from the segment a `clearflag` of it with no condition of its own is reachable (need
    `shown:<n>`); with no such clearer the edge is unknown and closed. `unknown_open` True (what the unread might give)
    opens it from the start when nothing clears the flag or a clearer has a condition of its own (a variable, a check).
    A `var_gated` edge (a ride whose script runs only behind a game variable) is unknown the same way: closed, and open
    only with `unknown_open`, or when its (from, to) is in `open_edges` (its condition read holding now)."""
    last = segments[-1]["index"] if segments else 0
    nodes = {n["id"]: n for n in graph.nodes}
    setters = (flag_setters or {}).get("setters", {})
    clearers = (flag_setters or {}).get("clearers", {})
    # a clearer that is itself an object hidden by a flag runs only once something shows it: a condition of its own
    hidden_objs = {(o["map"], o["local_id"]) for rows in (flag_setters or {}).get("hide_flag_of", {}).values()
                   for o in rows}
    flag_maps: dict[str, set[str]] = {}         # flag:<n> / shown:<n> -> the maps of the scripts that set / clear it
    adj: dict[str, list[tuple[str, frozenset[str]]]] = defaultdict(list)
    for e in graph.edges:
        if e["from"] in nodes and e["to"] in nodes:
            need = {GATE_MOVE[e["gate"]]} if e["gate"] in GATE_MOVE else set()
            if e.get("var_gated") and not unknown_open and (e["from"], e["to"]) not in (open_edges or ()):
                continue        # a ride behind a game variable: when it runs is not read, so it opens nothing
            if flag_setters is not None and e["gate"] == "story" and e.get("hide_flag") and not e.get("var_gated"):
                # a clearer behind a variable or a check of its own can not be placed: its segment is unknown
                rows = clearers.get(str(e["hide_flag"]), ())
                free_rows = [x for x in rows if not (x["needs"]["var"] or x["needs"]["flags"] or x["needs"]["items"])
                             and (x["map"], x.get("local_id")) not in hidden_objs]
                if unknown_open and len(free_rows) < len(rows) or unknown_open and not rows:
                    pass                    # what the unread might give: open from the start
                elif free_rows:
                    flag_maps[f"shown:{e['hide_flag']}"] = {x["map"] for x in free_rows}
                    need.add(f"shown:{e['hide_flag']}")
                else:
                    continue
            if not story and e["gate"] == "story":
                ck = e.get("checks") or {}
                if ck.get("items") or not ck.get("flags") or not all(setters.get(str(f)) for f in ck["flags"]):
                    continue
                # shortcut: a setter counts from its map's segment, its own needs are not read; upgrade if a setter
                # sits behind its own story check
                for f in ck["flags"]:
                    flag_maps[f"flag:{f}"] = {x["map"] for x in setters[str(f)]}
                    need.add(f"flag:{f}")
            if not story and (str(e["gate"]).startswith("flag_clear") or e.get("layout_flags")):
                continue        # a story flag holds it (a door of a layout swapped in while flags read so, too)
            if not script_warps and e["gate"] == "story" and not (
                    e.get("ride") and not (e.get("hide_flag") or e.get("var_gated") or e.get("checks"))):
                continue        # a ride with no condition (a cable car) is no ticket ferry: the walk pass keeps it
            if str(e["gate"]).startswith("item:"):
                need.add(e["gate"])   # a step trigger turns the player back until he carries the item
            if e["kind"] == "gate" and nodes[e["from"]]["kind"] == "land" and nodes[e["to"]]["kind"] == "water":
                need.add("Surf")      # entering water from land needs Surf whatever clears the shore cell
            adj[e["from"]].append((e["to"], frozenset(need)))
    sources = list(_item_sources(events))
    hm_items: dict[str, set[int]] = defaultdict(set)
    # the ROM's move names may be upper case (vanilla "CUT"): matched to the gate names case-blind
    fold = {m.casefold(): m for m in (*GATE_MOVE.values(), *hm_badge)}
    for e in events:
        if e.get("forbidden") or not e.get("tm_move_name"):
            continue
        mv = fold.get(e["tm_move_name"].casefold(), e["tm_move_name"])
        if e["type"] in ITEM_SOURCES and e.get("item") is not None:
            hm_items[mv].add(e["item"])
        elif e["type"] == "shop":
            for i in e.get("items", []):
                if i.get("item") is not None and i.get("tm_move_name") == e["tm_move_name"]:
                    hm_items[mv].add(i["item"])
    gated = {m for lst in adj.values() for _, ms in lst for m in ms} | set(hm_badge)
    for m in gated:
        if m.startswith("item:"):
            hm_items[m].add(int(m.split(":")[1]))      # opens where the item is obtainable, with no badge
    hm_items[MACH_BIKE] |= {e["item"] for e in events if str(e.get("item_name")).casefold() == MACH_BIKE.casefold() and e.get("item") is not None
                            and not e.get("forbidden")}

    r = Reach()
    r.usable_seg = {m: None for m in gated}
    r.moves_without_item = sorted(m for m in gated if not hm_items.get(m) and m not in flag_maps
                                  and m not in (GATE_MOVE["acro"], GATE_MOVE["bike"]))     # closed by design
    reached: set[str] = set()

    def expand(s: int, open_moves: set[str]) -> bool:
        grew = False
        q = deque(reached | {n for n in seeds if n in nodes})
        for n in list(q):
            if n not in reached:
                reached.add(n)
                r.node_seg[n] = s
                r.node_need[n] = frozenset()
                grew = True
        while q:
            a = q.popleft()
            for b, need in adj.get(a, ()):
                if not need <= open_moves:
                    continue
                nb = r.node_need.get(a, frozenset()) | need
                if b in reached:        # reached again this segment: keep only what every way found needs
                    if r.node_seg[b] != s or nb >= r.node_need[b]:
                        continue
                    nb = nb & r.node_need[b]
                else:
                    reached.add(b)
                    r.node_seg[b] = s
                    grew = True
                r.node_need[b] = nb
                q.append(b)
        return grew

    for s in range(last + 1):
        open_moves: set[str] = {m for m, u in r.usable_seg.items() if u is not None}
        while True:
            expand(s, open_moves)
            for n in reached:
                r.map_seg.setdefault(nodes[n]["map"], r.node_seg[n])
            for iid, mk in sources:
                if mk in r.map_seg and iid not in r.item_seg:
                    r.item_seg[iid] = r.map_seg[mk]
            now = {m for m in gated
                   if m not in open_moves and hm_badge.get(m, 0) <= s
                   and (any(r.item_seg.get(i, 99) <= s for i in hm_items.get(m, ()))
                        or any(k in r.map_seg for k in flag_maps.get(m, ())))}
            if not now:
                break
            for m in now:
                r.usable_seg[m] = s
            open_moves |= now
    return r


def _method_seg(method: str, maps: list[str], r: Reach, nodes_by_map: dict[str, list[dict]],
                rod_item: dict[str, int | None], rock_smash: str = "Rock Smash") -> int | None:
    """First segment `method` opens on `maps`; None when it can't be told."""
    segs = [r.node_seg[n["id"]] for k in maps for n in nodes_by_map.get(k, ())
            if n["id"] in r.node_seg and (method != "water" or n["kind"] == "water")]
    if not segs:
        return None
    first = min(segs)
    if method == "rock_smash":
        u = r.usable_seg.get(rock_smash)
        return None if u is None else max(first, u)
    if method in rod_item:
        iid = rod_item[method]
        got = None if iid is None else r.item_seg.get(iid)
        return None if got is None else max(first, got)
    return first


def _gates(method: str, maps: list[str], r: Reach, nodes_by_map: dict[str, list[dict]],
           level: int | None = None) -> list[str]:
    """The moves every way found to the earliest-reached node `method` uses on `maps` needs (plus Rock Smash for rocks),
    leaving out those already usable at segment `level` (they do not make the way late)."""
    best = min(((r.node_seg[n["id"]], n["id"]) for k in maps for n in nodes_by_map.get(k, ())
                if n["id"] in r.node_seg and (method != "water" or n["kind"] == "water")), default=None)
    need = set(r.node_need.get(best[1], ())) if best else set()
    if method == "rock_smash":
        need.add("Rock Smash")
    if level is not None:
        need = {m for m in need if r.usable_seg.get(m) is None or r.usable_seg[m] > level}
    return sorted(need)


def _conflict(level: int | None, reach: int | None, basis: str, gates: list[str], free: int | None = None,
              story: int | None = None, maybe: int | None = None) -> dict | None:
    """Show both segments when the data doubt the one given: reach at least 2 segments later than levels on a path that
    needs a gate; a story path at least 2 earlier than the free pass (its opening segment is not read); or a story
    script whose object's showing is not read reaching it earlier (`maybe`, against the story pass `story`)."""
    whys = []
    if basis == "reach" and level is not None and reach is not None and reach - level >= 2 and gates:
        # the free pass is compared: ways an NPC or a story script holds are not in it, so it says so
        whys.append(f"no path without {', '.join(gates)} among the ways no story event holds closed; a transport the "
                    "map data doesn't show may exist")
    if basis == "reach+levels" and free is not None and reach is not None and free - reach >= 2:
        whys.append("reached earlier only through a story script (a ride or warp) whose opening segment is not read")
    now = reach if reach is not None else level
    if maybe is not None and (story is None or maybe < story) and (now is None or maybe < now):
        whys.append(f"a story script offered by a hidden object or run behind a game variable (when it runs is not "
                    f"read) may reach it at segment {maybe}")
    return {"level": level, "reach": reach, "why": "; ".join(whys)} if whys else None


def _pick(free: int | None, story: int | None, level: int | None) -> tuple[int | None, str]:
    """The segment and its basis. `free` = reachable without story edges; `story` = reachable with them (a
    lower bound: a scripted warp or flag-cleared path may open only when the story gets there, which the
    level estimate says). A story path counts as max(story, level); the earlier of the two candidates wins,
    "reach" on a tie. Neither: (None, "levels")."""
    cands = []
    if free is not None:
        cands.append((free, 0, "reach"))
    if story is not None:
        cands.append((story if level is None else max(story, level), 1, "reach+levels"))
    if not cands:
        return None, "levels"
    v, _, b = min(cands)
    return v, b


def _ticket_access(maps: list[str], graph, walk: Reach, full: Reach, events: list[dict]) -> tuple[int, dict] | None:
    """For an area reached only through a script warp: the ticket that gates it, from the warp scripts' checks.
    A candidate is an item the script checks (checkitem) or the item whose gift sets a flag it checks (checkflag),
    given somewhere reachable. The entry warp with the fewest candidates wins (then the earliest port). Returns
    (segment = later of the port and the gift, access) or None when no check has a reachable source."""
    gifts: dict[int, list[dict]] = defaultdict(list)       # item id -> reachable sources
    by_flag: dict[int, set[int]] = defaultdict(set)        # flag a gift sets -> item id
    for e in events:
        if e.get("forbidden") or e["type"] not in ITEM_SOURCES or e.get("item") is None:
            continue
        if e.get("map") in full.map_seg:
            gifts[e["item"]].append(e)
        if e.get("flag") is not None:
            by_flag[e["flag"]].add(e["item"])
    nodes = {n["id"]: n["map"] for n in graph.nodes}
    best = None
    for e in graph.edges:
        if e["kind"] != "script_warp" or nodes.get(e["to"]) not in maps or e["from"] not in walk.node_seg:
            continue
        ck = e.get("checks") or {}
        cands = {i for i in ck.get("items", ()) if gifts.get(i)} | \
                {i for f in ck.get("flags", ()) for i in by_flag.get(f, ()) if gifts.get(i)}
        if cands:
            key = (len(cands), walk.node_seg[e["from"]])
            if best is None or key < best[0]:
                best = (key, cands)
    if best is None:
        return None
    (_n, port), cands = best
    first = lambda srcs: min(srcs, key=lambda g: full.map_seg[g["map"]])
    where = lambda g: (g["map"], g.get("x"), g.get("y"), g.get("object_id"), g.get("script"))
    common = set.intersection(*({where(g) for g in gifts[i]} for i in cands))
    if common:      # one giver hands out every candidate: name it
        src = first([g for i in cands for g in gifts[i] if where(g) in common])
        gift_seg = full.map_seg[src["map"]]
    else:           # different givers, which one counts is unknown: the latest of their earliest sources
        src = max((first(gifts[i]) for i in cands), key=lambda g: full.map_seg[g["map"]])
        gift_seg = full.map_seg[src["map"]]
    names = sorted({gifts[i][0].get("item_name") or str(i) for i in cands})
    giver = f"object {src['object_id']} at ({src.get('x')}, {src.get('y')})" if src.get("object_id") is not None \
        else f"({src.get('x')}, {src.get('y')})"
    return max(port, gift_seg), {
        "needs": names[0] if len(names) == 1 else None, "candidates": names,
        "from": {"map": src["map"], "map_name": src.get("map_name"), "giver": giver, "script": src.get("script"),
                 "segment": gift_seg}}


def _shut_ways(graph, full: Reach):
    """keys -> (earliest segment at which a closed way toward those maps is reached, the gates closing them), or None when
    no edge from a reached node leads there even with every gate open. A way the story pass did not cross is closed by
    a gate whose opening is not placed (an item with no source, an object shown by nothing read, a variable)."""
    into: dict[str, list[str]] = defaultdict(list)
    for e in graph.edges:
        into[e["to"]].append(e["from"])
    nodes = {n["id"]: n for n in graph.nodes}
    shut = [e for e in graph.edges if e["from"] in full.node_seg and e["to"] not in full.node_seg and e["to"] in nodes]

    def ways(maps: list[str], water: bool = False):
        goal = {n for n, v in nodes.items() if v["map"] in maps and (not water or v["kind"] == "water")}
        can, q = set(goal), deque(goal)
        while q:
            for a in into.get(q.popleft(), ()):
                if a not in can and a not in full.node_seg:     # back through unreached nodes only: the gates that
                    can.add(a)                                   # close this area, not every closed edge upstream
                    q.append(a)
        hit = [e for e in shut if e["to"] in can]
        if not hit:
            return None
        gates = sorted({(BIKE_WAYS[e["gate"]] if e["gate"] in BIKE_WAYS else
                         str(e["gate"]) if e["gate"] or e["kind"] != "warp" else
                         f"the door at {e['map']} {tuple(e['at'])} of a layout a map script swaps in")
                        + (" (behind a game variable)" if e.get("var_gated") else
                                          f" (offered by an object hidden by flag {e['hide_flag']})"
                                          if e.get("hide_flag") else "") for e in hit})
        return min(full.node_seg[e["from"]] for e in hit), gates
    return ways


def _gated_levels(level: int | None, shut, maybe: int | None = None) -> tuple[int, dict] | None:
    """For a level-basis segment with no open way: (the later of the level estimate, the segment the closing gates are
    first reached and `maybe`, where the way is first reached with every unread condition open; the conflict naming
    them); None when nothing closes the way (no way at all) or no level evidence."""
    if shut is None or level is None:
        return None
    at, gates = shut
    floor = max(at, maybe) if maybe is not None else at
    return max(level, floor), {"level": level, "reach": floor, "why": f"every way is closed by {', '.join(gates)}, "
                               f"whose opening is not placed: no earlier than segment {floor}, where that way is first "
                               "reached" + (" with every unread condition open" if floor != at else "")}


def apply_reach(areas: list[dict], graph, events: list[dict], segments: list[dict], seeds: set[str],
                hm_badge: dict[str, int], rods: dict[str, str] | None = None, flag_setters: dict | None = None) -> dict:
    """Add `first_segment_reach`, `segment_basis`, `order_reach` to every area and
    `opens_segment_reach` / `opens_basis` to every method (merged and per map). `rods`: method -> item name.

    Two passes: `free` (story = script_warp and flag_clear edges closed, but a script warp that checks only flags whose
    setters (`flag_setters`) are reachable opens from that segment) and `story` (open). Free pass
    only: that segment, basis "reach". With story edges the candidate is max(story-pass segment, the level
    estimate), basis "reach+levels" (a story edge is a lower bound, the levels say when the story gets
    there); when both exist the earlier wins (a boat shortens a surf-only route, see `_pick`). An area with no level
    evidence takes its fallback `first_segment` as the level too (a guess is no evidence for "earlier"). Neither:
    the level estimate, basis "levels". Methods follow the same rule.
    A third pass (story flags open, script warps closed) finds the areas with no level evidence reached only through
    a script warp (a ticket ferry: Battle Frontier, Southern / Faraway / Birth Island, Navel Rock). When the warp
    script checks a ticket that is given somewhere reachable (`_ticket_access`) the area gets basis "ticket",
    `access` {needs, candidates, from} and the later of the port's and the gift's segment. Otherwise it gets
    `event: true`, `first_segment_reach: null`, basis "event": not reachable in normal play as far as the data shows.
    Returns {"reach" (free), "story_reach", "on_levels", "reach_levels", "event_only", "ticket", "rods_unlocated"}."""
    free = compute_reach(graph, events, segments, seeds, hm_badge, story=False, flag_setters=flag_setters)
    full = compute_reach(graph, events, segments, seeds, hm_badge, story=True, flag_setters=flag_setters)
    maybe = compute_reach(graph, events, segments, seeds, hm_badge, story=True, flag_setters=flag_setters,
                          unknown_open=True)
    walk = compute_reach(graph, events, segments, seeds, hm_badge, story=True, script_warps=False)
    nodes_by_map: dict[str, list[dict]] = defaultdict(list)
    for n in graph.nodes:
        nodes_by_map[n["map"]].append(n)
    names: dict[str, int] = {}
    for e in events:
        if not e.get("forbidden") and e["type"] in (*ITEM_SOURCES, "shop"):
            got = [(e.get("item_name"), e.get("item"))] if e["type"] != "shop" else \
                [(i.get("item_name"), i.get("item")) for i in e.get("items", [])]
            for nm, iid in got:
                if nm and iid is not None:
                    names.setdefault(nm.casefold(), iid)       # case-blind: vanilla names are upper case
    rod_item = {m: names.get(nm.casefold()) for m, nm in (rods or {}).items()}
    on_levels, reach_levels, event_only, ticket = [], [], [], []
    ways = _shut_ways(graph, full)
    for a in areas:
        f = [free.map_seg[k] for k in a["maps"] if k in free.map_seg]
        st = [full.map_seg[k] for k in a["maps"] if k in full.map_seg]
        guess = a.get("first_segment_basis") == "none"   # first_segment is then the no-evidence fallback, not levels
        v, basis = _pick(min(f) if f else None, min(st) if st else None, a["first_segment"])
        a.pop("event", None)
        a.pop("access", None)
        tseg = None
        if guess and st and not any(k in walk.map_seg for k in a["maps"]):
            t = _ticket_access(a["maps"], graph, walk, full, events)
            if t:
                (tseg, a["access"]), basis = t, "ticket"
                v = tseg
                ticket.append(a["id"])
            else:
                v, basis = None, "event"
                a["event"] = True
                event_only.append(a["id"])
        mb = [maybe.map_seg[k] for k in a["maps"] if k in maybe.map_seg]
        gated = _gated_levels(a["first_segment"], ways(a["maps"]), min(mb) if mb else None) if basis == "levels" else None
        if gated:       # levels alone may not put it before the gate that closes every way is even reached
            v, basis = gated[0], "reach+levels"
        a["first_segment_reach"], a["segment_basis"] = v, basis
        a.pop("segment_conflict", None)
        c = gated[1] if gated else _conflict(a["first_segment"], v, basis, _gates("land", a["maps"], free, nodes_by_map,
                                                                              a["first_segment"]),
                                             min(f) if f else None, min(st) if st else None, min(mb) if mb else None)
        if c:
            a["segment_conflict"] = c
        if basis == "reach+levels":
            reach_levels.append(a["id"])
        elif basis == "levels":
            on_levels.append(a["id"])
        for container, keys in [(a["encounters"], a["maps"]),
                                *[(tabs, [k]) for k, tabs in (a.get("by_map") or {}).items()]]:
            for method, info in container.items():
                v, basis = _pick(_method_seg(method, keys, free, nodes_by_map, rod_item),
                                 _method_seg(method, keys, full, nodes_by_map, rod_item),
                                 info.get("available_from_segment"))
                gated = None
                if a.get("event"):
                    v, basis = None, "event"
                elif tseg is not None:
                    full_m = _method_seg(method, keys, full, nodes_by_map, rod_item)
                    v, basis = (None if full_m is None else max(full_m, tseg)), "ticket"
                elif basis == "levels" and (gated := _gated_levels(info.get("available_from_segment"),
                                                                     ways(keys, method == "water"),
                                                                     _method_seg(method, keys, maybe, nodes_by_map,
                                                                                 rod_item))):
                    v, basis = gated[0], "reach+levels"
                info["opens_segment_reach"] = v
                info["opens_basis"] = basis
                info.pop("segment_conflict", None)
                lvl = info.get("available_from_segment")
                c = gated[1] if gated else _conflict(lvl, v, basis, _gates(method, keys, free, nodes_by_map, lvl), *(
                    _method_seg(method, keys, x, nodes_by_map, rod_item) for x in (free, full, maybe)))
                if c:
                    info["segment_conflict"] = c
    eff = lambda a: a["first_segment_reach"] if a["segment_basis"] not in ("levels", "event") else a["first_segment"]
    ranked = sorted(areas, key=lambda a: (eff(a), a["first_segment_basis"] == "none",
                                          a["first_segment_level"] or 0, a["mapsec"]))
    for n, a in enumerate(ranked):
        a["order_reach"] = n
    return {"reach": free, "story_reach": full, "on_levels": on_levels, "reach_levels": reach_levels,
            "event_only": event_only, "ticket": ticket, "rods_unlocated": sorted(m for m, i in rod_item.items() if i is None)}
