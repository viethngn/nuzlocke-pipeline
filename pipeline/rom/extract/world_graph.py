"""Extract step `world_graph`: the ROM world graph (pipeline/world/graph.py) -> world_graph.json."""
from __future__ import annotations

import json

from pipeline.rom.extract.output import _atomic_write, extracted_dir

COMPACT_OVER_BYTES = 5_000_000


def step_world_graph(ctx) -> None:
    from pipeline.paths import rom_dir
    from pipeline.rom.extract.scan import badge_flags
    from pipeline.rom.field_moves import find_field_move_unlocks, find_field_moves
    from pipeline.rom.profile import save_profile
    from pipeline.world.graph import build_graph, extra_edges

    extra = extra_edges(rom_dir(ctx.rom_id) / "extra_edges.json")
    g = build_graph(ctx.rom, ctx.profile, ctx.data["maps"], extra)
    data = g.to_json()
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    compact = len(text.encode()) > COMPACT_OVER_BYTES
    if compact:
        text = json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n"
    _atomic_write(extracted_dir(ctx.rom_id) / "world_graph.json", text)
    ctx.data["world_graph"] = g
    notes = dict(g.notes)
    scripts = notes.pop("obstacle scripts", [])
    opened = notes.pop("ways a map script opens on load", [])
    notes["ways a map script opens on load (maps)"] = sorted({r["map"] for r in opened})
    unlocks, where = ({}, None)
    if getattr(getattr(ctx, "tables", None), "from_layout", False):     # 1.15.2 on: the game's own unlock check per field move
        unlocks, where = find_field_move_unlocks(ctx.rom, ctx.tables, badge_flags(ctx.profile))
        ctx.report.check("field-move badges from gFieldMoveInfo", bool(unlocks),
                         where + "".join(f"; {m} badge {u['badge']}" for m, u in unlocks.items()))
    fm = find_field_moves(scripts, unlocks)
    old = ctx.profile.mechanics.get("field_moves") or {}
    if "unlearned_hm_use" in old:       # found by `discover --only hm_unlearned`, not by the scripts: kept
        fm["unlearned_hm_use"] = old["unlearned_hm_use"]
        fm["evidence"]["unlearned_hm_use"] = (old.get("evidence") or {}).get("unlearned_hm_use")
    ctx.profile.mechanics["field_moves"] = fm
    save_profile(ctx.profile)
    ctx.report.table("world_graph", {
        **g.stats(), **{k: v for k, v in notes.items()},
        "json": "compact (no indentation)" if compact else "indented",
        "evidence": [f"obstacle script {s['script']} = {s['gate']}: used by {s['objects']} object events; "
                     f"walked, it checks badge flag {s['badge_flag']} (badge {s['badge']}, mechanics.badge_flags) and "
                     + (f"{s['move']} by {s['check']}" + (f" (HM item {s['hm_item']})" if "hm_item" in s else "")
                        + ", sets a field-effect argument" if s["check"] else
                        f"nothing else, and carries the player over ({s['move']})") for s in scripts]
        + [f"field moves (profile mechanics.field_moves): rule {fm['rule']}; badges "
           + ", ".join(f"{m} {b}" for m, b in fm["badges"].items())]
        + [f"field move {k}: {v}" for k, v in fm["evidence"].items()]
        + ["gates: surf = land/water adjacency by tile behaviour; waterfall = waterfall-behaviour tiles; "
           "whirlpool = water on either side of a whirlpool's objects; "
           "ledge = jump tiles (one-way); flag_clear:<n> = non-obstacle object with flagId n on a tile "
           "that splits a region; item_ball:<n> = an item ball with flagId n (picked up, it is gone); item:<id> = "
           "step triggers whose script pushes the player back unless the bag holds item id (triggers.py); an object "
           "with no flagId whose movement type never moves (navigator.STILL_TYPES) is solid unless a script of "
           "its map moves or removes it (applymovement / setobjectxy / setobjectxyperm / removeobject, notes 'objects moved by scripts')"]})
    ctx.report.check("world graph obstacle scripts found", len(scripts) >= 3,
                     ", ".join(sorted({s["gate"] for s in scripts})) or "none")
    ctx.report.check("field-move rule read from the obstacle scripts", fm["rule"] is not None or "rules" in fm,
                     fm["evidence"]["rule"])
    if extra:
        unplaced = [d for d in g.dropped if d["kind"] == "extra"]
        ctx.report.check("extra edges (extra_edges.json) placed", not unplaced,
                         f"{g.notes.get('extra edges', 0)} of {len(extra)} rides added"
                         + "".join(f"; {d['map']} at {d['at']}: {d['detail']}, a tile in no region" for d in unplaced))
    names = {f"{m.group}.{m.num}": m.mapsec_name for m in ctx.data["maps"]}
    secs = {f"{m.group}.{m.num}": m.mapsec for m in ctx.data["maps"]}
    pairs = sorted({(e["from"].split(":")[0], e["to"].split(":")[0]) for e in g.edges if e["kind"] == "script_warp"})
    cross = [(a_, b_) for a_, b_ in pairs if secs.get(a_) != secs.get(b_)]
    ctx.report.note(f"script warps: {g.notes.get('script warps', 0)} edges from {g.notes.get('script warp commands found', 0)} "
                    f"warp commands (gate story), + {g.notes.get('rides', 0)} rides (the player hidden on a map and shown on another); "
                    f"crossing map sections: "
                    + "; ".join(f"{names.get(a_) or a_} {a_} -> {names.get(b_) or b_} {b_}" for a_, b_ in cross))
    lays = g.notes.get("layouts", {})
    ctx.report.note("layout swaps (setmaplayoutindex): unconditional, the map built from that layout: "
                    + (", ".join(f"{names.get(k) or k} {k} layout {v}" for k, v in sorted(lays.items())) or "none")
                    + "; conditional, base layout plus conditional doors: "
                    + (", ".join(g.notes.get("layout swaps behind a condition (base layout, conditional doors)", []))
                       or "none"))
    for kind in sorted({d["kind"] + "/" + d["reason"] for d in g.dropped}):
        k, reason = kind.split("/")
        items = [d for d in g.dropped if d["kind"] == k and d["reason"] == reason]
        ctx.report.note(f"world graph dropped {len(items)} {k} edge(s): {reason} (e.g. "
                        + "; ".join(f"{names.get(d['map'], '')} {d['map']} at {d['at']} {d['detail']}"
                                    for d in items[:3]) + ")")
