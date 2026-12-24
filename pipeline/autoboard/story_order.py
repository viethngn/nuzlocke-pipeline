"""The story_order phase: the agent orders the extracted areas from the hack's docs; the driver checks the list, writes
a confirmed profile.area_order and re-runs extraction so areas and level-cap segments follow it."""

from __future__ import annotations

import json

from pipeline import paths
from pipeline.autoboard.agent import ask_agent
from pipeline.autoboard.live import _prompt
from pipeline.rom.extract import run_extract
from pipeline.rom.extract.output import extracted_dir
from pipeline.rom.profile import load_profile, save_profile

TASK = ("Put this ROM's areas in the order the story reaches them, from the hack's docs below (walkthrough first). "
        "You need no emulator for this: read the files. The areas (id, name, maps) as extracted from the ROM:\n\n"
        "{areas}\n\nDocs: {docs}\n\nBefore the ANSWER line, give your evidence: for each area, the doc and line or "
        "section that places it. Answer with a JSON list of the area ids above, story order first to last, each id "
        "at most once; leave out an area you cannot place. Example: "
        '`ANSWER: ["littleroot-town", "route-101"]`.')


def _check(answer: str | None, ids: list[str]) -> tuple[list[str] | None, str]:
    """(the order, "") when the answer is a JSON list of known ids without repeats, else (None, what is wrong)."""
    try:
        got = json.loads(answer or "")
    except ValueError:
        return None, f"not a JSON list: {answer!r}"
    if not isinstance(got, list) or not got or not all(isinstance(x, str) for x in got):   # [] would confirm map order
        return None, f"not a JSON list of area ids: {answer!r}"
    bad = [x for x in got if x not in ids] + sorted({x for x in got if got.count(x) > 1})
    return (None, "unknown or repeated ids: " + ", ".join(bad)) if bad else (got, "")


def phase_story_order(ctx) -> bool:
    from pipeline.autoboard.driver import _quiet    # driver imports this module

    ao = load_profile(ctx.rom_id).area_order or {}
    if ao.get("confirmed") and ao.get("by") != "agent":     # a person confirmed it: never overwritten
        ctx.state.notes.append(f"story_order: kept the area order confirmed by {ao.get('by') or 'hand'}; "
                               f"the agent was not asked")
        return True
    areas = json.loads((extracted_dir(ctx.rom_id) / "areas.json").read_text())["areas"]
    ids = [a["id"] for a in areas]
    docs = paths.rom_dir(ctx.rom_id) / "docs"
    files = sorted(str(f) for f in docs.iterdir()) if docs.is_dir() else []
    if not files:
        ctx.state.notes.append(f"story_order: no docs in {docs}: the agent ordered from the area data alone")
    task = TASK.format(areas="\n".join(json.dumps({k: a.get(k) for k in ("id", "name", "maps")}) for a in areas),
                       docs="\n".join(f"- {f}" for f in files) or "none: order from the area names and maps alone")
    why = ""
    for _ in (1, 2):            # one retry that names what was wrong
        reply = ask_agent(ctx.rom_id, _prompt(task + (f"\n\nYour last list was rejected: {why}." if why else "")),
                          kind="story_order", setting=ctx.state.agent)
        if not reply.ok:
            why = f"agent failed: {reply.why}"
            continue
        order, why = _check(reply.answer, ids)
        if order is not None:
            break
    else:                       # not a stop: the ROM still plays on the extracted (map) order
        ctx.state.notes.append(f"story_order: skipped, area order left unconfirmed: {why} "
                               f"(transcript {reply.transcript})")
        return True
    left = [i for i in ids if i not in order]
    if left:
        ctx.state.notes.append(f"story_order: areas the agent left out, appended in map order: {', '.join(left)}")
    prof = load_profile(ctx.rom_id)
    prof.area_order = {"order": order + left, "confirmed": True, "by": "agent", "evidence": reply.transcript.relative_to(paths.REPO).as_posix() if reply.transcript.is_relative_to(paths.REPO) else reply.transcript.name}
    save_profile(prof)
    code, out = _quiet(run_extract, ctx.rom_id, None)
    if code != 0:               # a stop: areas.json and the segments would still follow the old order
        ctx.state.notes.append(f"story_order: nuz extract exited {code}:\n{out}")
        return False
    ctx.state.notes.append(f"story_order: {len(order)} areas ordered by the agent (transcript {reply.transcript})")
    return True
