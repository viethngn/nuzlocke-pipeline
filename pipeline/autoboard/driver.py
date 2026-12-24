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
from pipeline.autoboard import report
from pipeline.autoboard.live import _progress, agent_ask, phase_discover, phase_intro, phase_launch  # noqa: F401 - run() finds phases by name
from pipeline.autoboard.report import phase_report  # noqa: F401 - run() finds phases by name
from pipeline.autoboard.state import State
from pipeline.autoboard.story_order import phase_story_order  # noqa: F401 - run() finds phases by name
from pipeline.cli import cmd_tables
from pipeline.dev import TEST_STORY
from pipeline.rom import doctor
from pipeline.rom.discover import discover
from pipeline.rom.engine import DATA_DIR
from pipeline.rom.extract import run_extract
from pipeline.rom.identify import identify
from pipeline.rom.engine import EXPANSION_LAYOUTS, engine_version
from pipeline.rom.layout import LAYOUT_FILES, LayoutSpec, engine_of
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
    """fn's exit code and everything it printed; an exception is exit 1 with its traceback, a SystemExit its code
    (1 when it carries a message)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = fn(*a)
        except SystemExit as e:
            print(e)
            code = e.code if isinstance(e.code, int) else 1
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
    with open(ctx.rom_path, "rb") as f:
        eng = engine_of(f.read(0x1000))
    # the RHH header names the expansion version: its layout, not a stride guess (1.15.2's structs differ from 1.9.3's)
    picked = (eng[0], EXPANSION_LAYOUTS[engine_version(eng[1])]) if eng else pick_layout(RomImage(ctx.rom_path), measured)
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
    ctx.state.notes.append(f"static: layout {picked[0]} ({picked[1]})" + (f", engine {eng[1]} from the ROM header"
                                                                          if eng else ""))
    for name, fn, args in (("nuz onboard", _onboard, (ctx.rom_path, picked[0])),
                           ("nuz tables", cmd_tables, (argparse.Namespace(rom_id=ctx.rom_id, json=False),)),
                           ("nuz extract", run_extract, (ctx.rom_id, None))):
        code, out = _quiet(fn, *args)
        if code != 0:
            hint = (f"\n(this ROM is built on {eng[1]}: a hack that changes its structs needs "
                    f"roms/{ctx.rom_id}/engine_patch.json first, made from its source by scripts/gen_engine_data.py "
                    "--base)" if eng and not (paths.rom_dir(ctx.rom_id) / "engine_patch.json").exists() else "")
            ctx.state.notes.append(f"static: {name} exited {code}:\n{out}{hint}")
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


def _fix(command: str) -> tuple:
    """(fn, args) for a doctor row's `nuz extract <id> [--only <step>]` or `nuz tables <id>` fix, as the static
    phase calls them."""
    words = command.split()
    if words[1] == "tables":
        return cmd_tables, (argparse.Namespace(rom_id=words[2], json=False),)
    return run_extract, (words[2], words[4:] or None)


# The steps doctor names after these need what they find (reading the state, the dev cheats): no agent call is spent on
# them before.
PREREQS = ("party", "saveblock2")
SETUP_ASK = ("This step asks no question and presses keys itself only once the game is in the state above. Get the "
             "game into that state, stop there with nothing else pressed, then answer ready")


def phase_doctor(ctx: Ctx) -> bool:
    """Run doctor; while a play tool is not ready, run the discover steps it names (two attempts each, the agent
    answering with the state the step needs) and its extract/tables fixes (once each). `dev_` tools are test cheats:
    reported, never waited on; unverified items never block. A pass ends at a PREREQS step that found nothing."""
    fixed: set[str] = set()
    while True:
        rep = doctor.diagnose(ctx.rom_id)
        if all(t["status"] == "ready" or report.needs_person(t) for t in rep["tools"]
               if not t["tool"].startswith("dev_")):
            return True
        ran, blocked = False, "no step has attempts left"
        fixes = {r["fix"]["command"] for t in rep["tools"] for r in t["requires"]
                 if not r["present"] and r.get("fix") and r["fix"]["command"].split()[1] in ("extract", "tables")}
        for cmd in sorted(fixes - fixed):
            fixed.add(cmd)
            ran = True
            fn, args = _fix(cmd)
            code, out = _quiet(fn, *args)
            ctx.state.notes.append(f"doctor: {cmd} exited {code}" + (f":\n{out}" if code else ""))
        for s in rep["steps_to_run"]:
            step = s["command"].split("--only ")[1]
            key = f"doctor:{step}"
            if ctx.state.attempts.get(key, 0) >= 2:
                if step in PREREQS:
                    blocked = f"`{step}` has no attempts left and the steps after it need what it finds"
                    break
                continue
            ctx.state.attempts[key] = ctx.state.attempts.get(key, 0) + 1
            ctx.state.save()        # a resume continues the count
            ran, entry = True, {}
            try:
                asked: list[str] = []
                base = agent_ask(ctx, step, s["when"])

                def ask(q: str, base=base, asked=asked) -> str:
                    asked.append(q)
                    return base(q)
                discover(ctx.rom_id, ask=ask, only={step})
                # discovery.json holds only this run's steps: a step that returned pending/skipped found nothing
                entry = next((e for e in _progress(ctx.rom_id).get("steps", []) if e.get("name") == step), {})
                if entry.get("status") != "done" and not asked and s["when"]:
                    # a step that asks nothing (it checks the state itself) found the game elsewhere: the agent sets
                    # the state up, then the step runs again in the same attempt (D-549)
                    base(SETUP_ASK)
                    discover(ctx.rom_id, ask=ask, only={step})
                    entry = next((e for e in _progress(ctx.rom_id).get("steps", []) if e.get("name") == step), {})
                if entry.get("status") == "done":
                    ctx.state.notes.append(f"doctor: discover --only {step}: done (attempt {ctx.state.attempts[key]})")
                else:
                    ctx.state.notes.append(f"doctor: discover --only {step}: attempt {ctx.state.attempts[key]} found "
                                           f"nothing: {entry.get('reason') or entry.get('status') or 'no step entry'}")
            except (Exception, SystemExit) as e:     # noqa: BLE001 - find_rom and friends exit; the note keeps why
                ctx.state.notes.append(f"doctor: discover --only {step}: attempt {ctx.state.attempts[key]} failed: "
                                       f"{type(e).__name__}: {e}\n"       # the last two frames: where it broke
                                       + "".join(traceback.format_exc(limit=-2).splitlines(keepends=True)[1:-1]))
            if step in PREREQS and entry.get("status") != "done":
                break
        if not ran:
            ctx.state.notes.append(f"doctor: stopped, {blocked}: "
                                   + doctor.render(rep).splitlines()[-1])
            return False


def run(rom_path: Path, agent: str | None = None, until: str | None = None) -> int:
    """0: every phase passed (or stopped after `until`); 1: stopped with a report; 2: refused (a real run is active, or
    the ROM dir has a profile with data that --auto did not write)."""
    real = _real_run()
    if real:
        print(f"refused: a real run is active ({real}); onboarding launches the game and cheats", file=sys.stderr)
        return 2
    rom_path = Path(rom_path)
    rom_id = rom_id_for(identify(rom_path))
    state = State.load(rom_id)
    state.agent = agent or state.agent
    try:
        prof = load_profile(rom_id)
    except ProfileError:
        prof = None
    if prof and (prof.rom_tables or prof.symbols) and not State.path(rom_id).exists():
        print(f"refused: roms/{rom_id}/ already has a profile with data and was not onboarded by --auto; "
              f"`nuz onboard --auto` would rewrite it (onboard by hand there, or move it away)", file=sys.stderr)
        return 2
    state.save()            # from here the ROM dir is --auto's: a crash mid-static resumes instead of refusing
    ctx = Ctx(rom_path, rom_id, state)
    for i, name in enumerate(PHASES):
        # the emulator is a precondition, not a one-off: launch again (a no-op while the bridge is up) on a resume
        relaunch = name == "launch" and name in state.done and any(p not in state.done for p in PHASES[i + 1:])
        if name not in state.done or relaunch:
            phase = globals().get(f"phase_{name}")
            try:
                ok = phase(ctx) if phase else False
            except (Exception, SystemExit):  # noqa: BLE001 - a crashed phase is a stop with its traceback, never a missing report
                state.notes.append(f"{name}: raised:\n{traceback.format_exc()}")
                ok = False
            if phase is None:
                state.notes.append(f"{name}: phase not implemented yet")
            if not ok:
                try:
                    report.write_report(ctx, stopped=name)
                except Exception as e:  # noqa: BLE001 - the stop is the result; the report error goes to the notes
                    state.notes.append(f"report: not written: {type(e).__name__}: {e}")
                state.save()
                print(f"stopped in {name}: see {paths.rom_dir(rom_id) / 'onboarding_report.md'}", file=sys.stderr)
                return 1
            if name not in state.done:
                state.done.append(name)
            state.save()
        if name == until:
            return 0
    return 0
