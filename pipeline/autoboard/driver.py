"""`nuz onboard --auto`: run the onboarding phases in order, resumable from roms/<id>/onboarding/state.json.

Each phase is `phase_<name>(ctx) -> bool`; a phase already in `state.done` is skipped, False stops the run with a
report (roms/<id>/onboarding_report.md)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from pipeline import paths
from pipeline.autoboard.state import State
from pipeline.cli import cmd_tables
from pipeline.dev import TEST_STORY
from pipeline.rom.engine import DATA_DIR
from pipeline.rom.extract import run_extract
from pipeline.rom.identify import identify
from pipeline.rom.layout import LAYOUT_FILES, LayoutSpec
from pipeline.rom.onboard import onboard, rom_id_for
from pipeline.rom.tables import discover_tables
from pipeline.run import context
from pipeline.world.rom_image import RomImage

PHASES = ["static", "launch", "intro", "discover", "story_order", "doctor", "report"]
STRIDES = {"species": "species", "moves": "move", "items": "item"}   # found table -> layout struct


@dataclass
class Ctx:
    rom_path: Path
    rom_id: str
    state: State


def pick_layout(rom: RomImage, measured: dict | None = None) -> tuple[str, str] | None:
    """(layout key, layout file) whose table finders find species, moves and items at its struct sizes; None when no
    layout matches. `measured` gets the strides found per layout."""
    measured = {} if measured is None else measured
    for key, f in LAYOUT_FILES.items():
        d = json.loads((DATA_DIR / f).read_text())
        found = discover_tables(rom, LayoutSpec(d["name"], d["structs"]))      # read-only: no profile
        got = {n: found.get(n, {}).get("stride") for n in STRIDES}
        measured[key] = got
        if all(got[n] == d["structs"][s]["size"] for n, s in STRIDES.items()):
            return key, f
    return None


def _quiet(fn, *a) -> tuple[int, str]:
    """fn's exit code and everything it printed."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = fn(*a)
    return code, out.getvalue()


def phase_static(ctx: Ctx) -> bool:
    base = identify(ctx.rom_path).base_guess
    if base != "E":         # FireRed has vanilla Emerald's struct sizes: strides alone would pick vanilla
        ctx.state.notes.append(f"static: base not supported yet: {base}")
        return False
    measured: dict = {}
    picked = pick_layout(RomImage(ctx.rom_path), measured)
    if picked is None:
        ctx.state.notes.append(f"static: engine not supported: no layout matches (strides found per layout: "
                               f"{measured})")
        return False
    try:
        _quiet(onboard, ctx.rom_path, picked[0])
    except ValueError as e:
        ctx.state.notes.append(f"static: onboard failed: {e}")
        return False
    ctx.state.notes.append(f"static: layout {picked[0]} ({picked[1]})")
    for name, fn, args in (("nuz tables", cmd_tables, (argparse.Namespace(rom_id=ctx.rom_id, json=False),)),
                           ("nuz extract", run_extract, (ctx.rom_id, None))):
        code, out = _quiet(fn, *args)
        if code != 0:
            ctx.state.notes.append(f"static: {name} exited {code}:\n{out}")
            return False
    return True


def _real_run() -> str | None:
    """The active run when it is not a test run (story `pipeline-tests`), else None."""
    run = context.active_run()
    if run is None:
        return None
    try:
        story = context.load_run_json(run.dir).get("story")
    except (OSError, ValueError):
        story = None
    return None if story == TEST_STORY else f"{run.rom_id}/{run.run_id} (story {story!r})"


def _report(ctx: Ctx) -> None:
    f = paths.rom_dir(ctx.rom_id) / "onboarding_report.md"
    f.write_text(f"# Onboarding report: {ctx.rom_id}\n\n- Phases done: {', '.join(ctx.state.done) or 'none'}\n\n"
                 + "".join(f"- {n}\n" for n in ctx.state.notes))


def run(rom_path: Path, agent: str | None = None, until: str | None = None) -> int:
    """0: every phase passed (or stopped after `until`); 1: stopped with a report; 2: refused (a real run is active)."""
    real = _real_run()
    if real:
        print(f"refused: a real run is active ({real}); onboarding launches the game and cheats", file=sys.stderr)
        return 2
    rom_path = Path(rom_path)
    rom_id = rom_id_for(identify(rom_path))
    state = State.load(rom_id)
    state.agent = agent or state.agent
    ctx = Ctx(rom_path, rom_id, state)
    for name in PHASES:
        if name not in state.done:
            phase = globals().get(f"phase_{name}")
            ok = phase(ctx) if phase else False
            if phase is None:
                state.notes.append(f"{name}: phase not implemented yet")
            if not ok:
                state.save()
                _report(ctx)
                print(f"stopped in {name}: see {paths.rom_dir(rom_id) / 'onboarding_report.md'}", file=sys.stderr)
                return 1
            state.done.append(name)
            state.save()
        if name == until:
            return 0
    return 0
