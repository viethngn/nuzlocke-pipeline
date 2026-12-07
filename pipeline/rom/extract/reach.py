"""Extract step `reach`: reach-based area order and method opening (pipeline/world/reach.py) -> areas.json."""
from __future__ import annotations

from pipeline.rom.extract.output import write_json
from pipeline.rom.extract.story import METHOD_ROD
from pipeline.rom.field_moves import field_move_badges, field_moves


def start_nodes(areas: list[dict], graph) -> tuple[set[str], str]:
    """Start nodes and the evidence for them: the largest land region of the first map of the first area
    in the level-based order (the area the story starts in; the truck map's exit is scripted, so it has
    no edges of its own)."""
    for a in sorted(areas, key=lambda a: a["order"]):
        for k in a["maps"]:
            land = [n for n in graph.nodes if n["map"] == k and n["kind"] == "land"]
            if land:
                best = max(land, key=lambda n: n["tiles_count"])
                return {best["id"]}, (f"start = node {best['id']} (largest land region, {best['tiles_count']} tiles) "
                                      f"on map {k}, the first map of area {a['id']}, the first in the level-based order")
    return set(), "no start node: no land region on any area's maps"


def step_reach(ctx) -> None:
    from pipeline.rom.extract.flags import flag_setters
    from pipeline.world.reach import apply_reach

    doc = ctx.data["areas"]
    graph = ctx.data["world_graph"]
    ev = [e for e in ctx.data["script_events"] if not e.get("forbidden")]
    segments = ctx.data["bosses"]["segments"]
    areas = doc["areas"]
    seeds, evidence = start_nodes(areas, graph)
    setters = flag_setters(ctx.rom, ctx.profile, ctx.data["maps"])[0]      # the flag_setters step keeps no ctx.data
    fm = field_moves(ctx.profile)
    out = apply_reach(areas, graph, ev, segments, seeds, field_move_badges(ctx.profile), rods=METHOD_ROD,
                      flag_setters=setters)
    r = out["reach"]
    write_json(ctx.rom_id, "areas", doc)
    changed = [a for a in areas if a["segment_basis"] == "reach" and a["first_segment_reach"] != a["first_segment"]]
    ctx.report.table("reach", {
        "areas": len(areas), "on reach (free pass or earlier story path)": len(areas) - len(out["on_levels"]) - len(out["reach_levels"])
        - len(out["event_only"]) - len(out["ticket"]),
        "on level basis (no path)": len(out["on_levels"]),
        "on reach+levels (story edges only)": len(out["reach_levels"]), "event-only": len(out["event_only"]),
        "ticket-gated (script warp whose script checks a ticket given somewhere reachable)": len(out["ticket"]),
        "first segment changed": len(changed),
        "nodes reached": len(r.node_seg), "of": len(graph.nodes),
        "moves usable from segment": ", ".join(f"{m} {s}" for m, s in sorted(r.usable_seg.items())),
        "evidence": [evidence,
                     "two passes: free (script_warp and flag_clear edges closed, but a script warp checking only flags that "
                     "scripts on reachable maps set opens then) and story (open); an area reachable only through "
                     "story edges gets max(story segment, level estimate) (basis reach+levels); the earlier candidate wins",
                     "gates: a move is open from the segment where its badge is owned and its HM item is "
                     "obtainable on a map reachable by then; ledge, water-to-land and flag_clear edges are open "
                     "(story flags are not simulated: a flag_clear edge may be a harmless NPC or a story blocker)",
                     "HM badges from profile mechanics.field_moves: " + "; ".join(
                         f"{m} {b} ({fm['evidence'].get(m) or fm.get('basis', 'no evidence')})"
                         for m, b in fm["badges"].items())]})
    ctx.report.check("start node found", bool(seeds), evidence)
    closed = _closed_in_rom(ctx, r.moves_without_item)
    missing = [m for m in r.moves_without_item if m not in closed]
    ctx.report.check("every HM gate has an HM item", not missing,
                     (", ".join(missing) or "all located") + "".join(f"; {m}: {why}" for m, why in closed.items()))
    if out["on_levels"]:
        ctx.report.note("areas left on the level basis (no path from the start even with every gate open): "
                        + ", ".join(out["on_levels"]))
    if out["event_only"]:
        ctx.report.note("event-only areas (no level evidence, reached only through a script warp whose script checks "
                        "nothing given in the data): event true, first_segment_reach null: " + ", ".join(out["event_only"]))
    for aid in out["ticket"]:
        a = next(x for x in areas if x["id"] == aid)
        acc, f = a["access"], a["access"]["from"]
        ctx.report.note(f"ticket-gated area {aid}: segment {a['first_segment_reach']}; the warp script checks "
                        f"{acc['needs'] or 'one of ' + ', '.join(acc['candidates'])}, given by {f['giver']} on "
                        f"{f['map_name']} {f['map']} (script {f['script']}, segment {f['segment']})")
    if out["rods_unlocated"]:
        ctx.report.note("rods not located in the scripts, opens_segment_reach null: " + ", ".join(out["rods_unlocated"]))
    conflicts = [f"{a['id']}: level {a['segment_conflict']['level']}, reach {a['segment_conflict']['reach']} "
                 f"({a['segment_conflict']['why'].split(';')[0]})" for a in areas if a.get("segment_conflict")]
    for a in areas:
        for m, e in a["encounters"].items():
            c = e.get("segment_conflict")
            if c:
                conflicts.append(f"{a['id']} {m}: level {c['level']}, reach {c['reach']} ({c['why'].split(';')[0]})")
    ctx.report.table("Reach vs levels conflicts", {"count": len(conflicts), "areas": sum(1 for a in areas if a.get("segment_conflict")),
                                                    "methods": len(conflicts) - sum(1 for a in areas if a.get("segment_conflict")),
                                                    "evidence": conflicts})
    ctx.report.note("reach segment = earliest possible (all warps and connections free; a boat is modelled only as a "
                    "script that hides the player and shows him on another map; story-only blockers are not modelled); area `order` stays the confirmed/level order, `order_reach` is the reach order")
    ctx.data["reach"] = r


def _closed_in_rom(ctx, moves: list[str]) -> dict[str, str]:
    """Gated moves this ROM gives no way to use, so their gates stay closed by design (not a miss), with why:
    Dive when no TM/HM item teaches it; the Mach Bike (1.15.2 on) when no obtainable bike item rides it. Bike items:
    the items sharing the field-use function of the engine's own bike ids (engine data item_bicycle / item_mach_bike
    / item_acro_bike: ItemUseOutOfBattle_Bike, src/data/items.h); one rides the Mach Bike when its secondaryId is
    MACH_BIKE or STANDARD_BIKE (src/item_use.c ItemUseOnFieldCB_Bike). No rule, no closing: the gate stays missing."""
    from pipeline.rom.layout import load_layout
    from pipeline.rom.tables import _addr, from_layout
    from pipeline.world.reach import MACH_BIKE
    items = list((ctx.data.get("items") or {}).values())       # items.json: {id: item}
    out = {}
    tm_read = any(i.get("tm_move_name") for i in items)        # no TM data read: Dive stays missing, never closed
    if "Dive" in moves and tm_read and not any(str(i.get("tm_move_name")).casefold() == "dive" for i in items):
        out["Dive"] = "no TM/HM item teaches Dive in this ROM: Dive gates are absent (closed)"
    if MACH_BIKE not in moves or not from_layout(ctx.profile):
        return out
    lay = load_layout(ctx.profile)
    mech = lay.mechanics
    by_id = {i.get("id"): i for i in items}
    funcs = {by_id[mech[k]].get("field_use_func") for k in ("item_bicycle", "item_mach_bike", "item_acro_bike")
             if mech.get(k) in by_id}
    if len(funcs) != 1 or None in funcs or "mach_bike" not in mech:
        return out
    func, = funcs
    t = ctx.profile.rom_tables["items"]
    a0, stride = _addr(t["addr"]), int(t["stride"])
    off = lay.structs["item"]["secondary_id"]
    bikes = {i["id"]: ctx.rom.u16(a0 + i["id"] * stride + off) for i in items
             if i.get("sources") and i.get("field_use_func") == func}
    if not any(v in (mech["mach_bike"], mech.get("standard_bike")) for v in bikes.values()):
        out[MACH_BIKE] = ("no obtainable item rides the Mach Bike (bike items given: "
                          + (", ".join(f"{k} secondaryId {v}" for k, v in sorted(bikes.items())) or "none")
                          + "): Mach Bike gates are impassable")
    return out
