"""`nuz onboard --auto`: run the onboarding phases in order, resumable from roms/<id>/onboarding/state.json.

Each phase is `phase_<name>(ctx) -> bool`; a phase already in `state.done` is skipped, False stops the run with a
report (roms/<id>/onboarding_report.md)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path

from pipeline import paths
from pipeline.autoboard.live import phase_discover, phase_intro, phase_launch  # noqa: F401 - run() finds phases by name
from pipeline.autoboard.state import State
from pipeline.autoboard.story_order import phase_story_order  # noqa: F401 - run() finds phases by name
from pipeline.cli import cmd_tables
from pipeline.dev import TEST_STORY
from pipeline.rom.engine import DATA_DIR
from pipeline.rom.extract import run_extract
from pipeline.rom.identify import identify
from pipeline.rom.layout import LAYOUT_FILES, LayoutSpec
from pipeline.rom.onboard import onboard, rom_id_for
from pipeline.rom.profile import ProfileError, load_profile, save_profile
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
    """fn's exit code and everything it printed; an exception is exit 1 with its traceback."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = fn(*a)
        except Exception:  # noqa: BLE001 - the stop note keeps what it printed and why it failed
            traceback.print_exc()
            code = 1
    return code, out.getvalue()


def _onboard(rom_path: Path, layout: str) -> int:
    """onboard keeps an existing profile's layout: a skeleton (checked to have no data) takes the pick."""
    prof = load_profile(onboard(rom_path, layout))
    if prof.layout != layout:
        prof.layout = layout
        save_profile(prof)
    return 0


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
    # checked before onboard: onboard applies pret symbols on a known SHA-1, so afterwards a skeleton has data too
    try:
        prof = load_profile(ctx.rom_id)
    except ProfileError:
        prof = None
    if prof and (prof.rom_tables or prof.symbols) and prof.layout != picked[0]:
        ctx.state.notes.append(f"static: profile layout {prof.layout} differs from the picked {picked[0]}: remove "
                               f"roms/{ctx.rom_id}/profile.json or fix the layout")
        return False
    ctx.state.notes.append(f"static: layout {picked[0]} ({picked[1]})")
    for name, fn, args in (("nuz onboard", _onboard, (ctx.rom_path, picked[0])),
                           ("nuz tables", cmd_tables, (argparse.Namespace(rom_id=ctx.rom_id, json=False),)),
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
    for i, name in enumerate(PHASES):
        # the emulator is a precondition, not a one-off: launch again (a no-op while the bridge is up) on a resume
        relaunch = name == "launch" and name in state.done and any(p not in state.done for p in PHASES[i + 1:])
        if name not in state.done or relaunch:
            phase = globals().get(f"phase_{name}")
            ok = phase(ctx) if phase else False
            if phase is None:
                state.notes.append(f"{name}: phase not implemented yet")
            if not ok:
                state.save()
                _report(ctx)
                print(f"stopped in {name}: see {paths.rom_dir(rom_id) / 'onboarding_report.md'}", file=sys.stderr)
                return 1
            if name not in state.done:
                state.done.append(name)
            state.save()
        if name == until:
            return 0
    return 0
