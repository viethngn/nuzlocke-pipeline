from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline.paths import rom_dir
from pipeline.rom.identify import identify, known_rom_id


def cmd_identify(args: argparse.Namespace) -> int:
    info = identify(Path(args.rom))
    print(f"sha1:      {info.sha1}")
    print(f"size:      {info.size}")
    print(f"title:     {info.title}")
    print(f"code:      {info.game_code}")
    print(f"base:      {info.base_guess}")
    print(f"engine:    {info.engine or 'no RHH header (not pokeemerald-expansion)'}")
    print(f"rom_id:    {known_rom_id(info.sha1) or 'unknown'}")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    from pipeline.rom.discover import ALL_STEPS, EXTRA_STEPS, PENDING_M2, PRESSING_STEPS, Found, discover

    only = None
    if args.only:
        only = {n.strip() for n in args.only.split(",") if n.strip()}
        bad = only - set(ALL_STEPS) - set(EXTRA_STEPS)
        if bad:
            print(f"unknown step(s) {sorted(bad)}; choose from {', '.join(ALL_STEPS + EXTRA_STEPS)}", file=sys.stderr)
            return 2
        # battle_text_wait decides when a battle "?" line gets an A; egg_hatch needs a hatch; battle_turn plays
        # four turns of a battle, battle_flag a battle: test runs only
        for step in sorted(only & {"battle_text_wait", "egg_hatch", "battle_turn", "battle_flag"}):
            from pipeline.dev import DevError, require_test_run
            try:
                require_test_run(args.rom_id)
            except DevError as e:
                print(f"refused: {step} runs only on a test run ({e})", file=sys.stderr)
                return 1
    found = Found()
    from pipeline.dev import DevError
    from pipeline.rom.profile import ProfileError
    try:
        prof = discover(args.rom_id, layout=args.layout, ask=lambda q: input(q + " > "),
                        only=only, out=found)
    except DevError as e:
        steps = sorted((only or set(ALL_STEPS)) & PRESSING_STEPS)
        print(f"refused: {', '.join(steps)} presses keys: never on a real run ({e})", file=sys.stderr)
        return 1
    except ProfileError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    left = [n for n in PENDING_M2 + ["gPlayerAvatar"] if n not in prof.symbols]
    print(f"wrote profile with {len(prof.symbols)} symbols; deferred: {', '.join(left) or 'none'}")
    for name, why in found.pending.items():
        print(f"pending {name}: {why}")
    for name, why in found.skipped.items():
        print(f"skipped {name}: {why}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from pipeline.rom.doctor import run
    from pipeline.rom.profile import ProfileError

    try:
        print(run(args.rom_id, as_json=args.json))
    except ProfileError as e:
        print(f"error: {e}", file=sys.stderr)
    return 0                 # a report: always 0


def cmd_onboard(args: argparse.Namespace) -> int:
    if args.auto:
        from pipeline.autoboard.driver import run

        if args.layout:
            print("error: --layout does not go with --auto: --auto picks the layout from the ROM's tables",
                  file=sys.stderr)
            return 2

        return run(Path(args.rom), agent=args.agent)
    from pipeline.rom.onboard import onboard

    print(onboard(Path(args.rom), layout=args.layout))
    return 0


def cmd_new_run(args: argparse.Namespace) -> int:
    from pipeline.rom.onboard import new_run

    print(new_run(args.rom_id, args.run_id, story=args.story, adopt=args.adopt))
    return 0


def _find_run(run_id: str, rom: str | None = None, *, command: str = "check-log") -> Path:
    from pipeline import paths

    found = sorted(paths.ROMS.glob(f"{rom or '*'}/runs/{run_id}/events.jsonl"))
    if not found:
        raise SystemExit(f"error: no run {run_id!r} under roms/{rom or '*'}/runs/")
    if len(found) > 1:  # run ids are per ROM: never guess which one the operator meant
        roms = ", ".join(p.parents[2].name for p in found)
        raise SystemExit(f"error: run {run_id!r} exists for several ROMs ({roms}); "
                         f"name one: nuz {command} <rom_id> {run_id}")
    return found[0].parent


def cmd_check_log(args: argparse.Namespace) -> int:
    import json

    from pipeline.run.check_log import check_log

    gaps = check_log(_find_run(args.run_id, args.rom_id))
    if args.json:
        print(json.dumps(gaps, indent=1))
    else:
        for g in gaps:
            print(f"{g['kind']:24} {g['event']:10} {g['detail']}")
        print(f"{len(gaps)} gap(s)" if gaps else "log is complete")
    return 1 if gaps else 0


def cmd_run_report(args: argparse.Namespace) -> int:
    import json

    from pipeline.run.report import format_report, run_report

    report = run_report(_find_run(args.run_id, args.rom_id, command="run-report"))
    print(json.dumps(report, indent=1, ensure_ascii=False) if args.json else format_report(report))
    return 0


def cmd_dev(args: argparse.Namespace) -> int:
    from pipeline.run.control import operation_lock

    with operation_lock():
        return _cmd_dev(args)


def _cmd_dev(args: argparse.Namespace) -> int:
    from pipeline import dev
    from pipeline.emu.client import EmuClient
    from pipeline.launch import launch
    from pipeline.rom.profile import load_profile

    if not rom_dir(args.rom_id).is_dir():     # a forgotten rom id shifts the arguments: say that, not "wrong run"
        usage = " ".join(["<rom-id>", {"give-item": "<item> <qty>", "remove-item": "<item> [--qty n]", "set-money": "<amount>",
                                     "set-party-mon": "<party-slot> [--level ...]", "set-flag": "<flag> <on|off>", "set-var": "<var> <value>",
                                     "set-badges": "<count>", "add-party-mon": "<party-slot>", "warp": "<map-group> <map-num> <x> <y>"
                                     }.get(args.dev_cmd, "")]).strip()
        print(f"refused: unknown ROM id {args.rom_id!r} (usage: nuz dev {args.dev_cmd} {usage})")
        return 1
    try:
        run = dev.require_test_run(args.rom_id)
        port = launch._read_session().get("port")
        c = EmuClient(port=port) if port is not None else EmuClient()
        prof = load_profile(args.rom_id)
        try:
            out = dev.cheat(run, c, prof, args.dev_cmd, {k: v for k, v in vars(args).items() if k in dev.CHEAT_ARGS})
        except dev.DevError:
            raise
        except Exception as e:      # logged by dev.cheat: the cheat may have landed
            print(f"failed: {type(e).__name__}: {e}")
            return 1
    except dev.DevError as e:
        print(f"refused: {e}")
        return 1
    print(out)
    return 0


def cmd_recover(args: argparse.Namespace) -> int:
    from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient
    from pipeline.launch import launch
    from pipeline.run import control
    from pipeline.run.context import active_run
    from pipeline.run.saves import recover

    try:
        with control.operation_lock():
            active = active_run()
            if active is None or (active.rom_id, active.run_id) != (args.rom_id, args.run_id):
                playing = f"{active.rom_id}/{active.run_id}" if active else "no run (.nuz/session.json)"
                raise ValueError(f"the emulator is playing {playing}; start {args.rom_id}/{args.run_id} "
                                 "with ./start.sh ROM_ID RUN_ID --recover --reason TEXT")
            port = launch._read_session().get("port")
            client = EmuClient(port=port) if port is not None else EmuClient()
            try:
                control.mark_recovery()   # the MCP server rebuilds its context after the load
                path = recover(client, active.dir, args.reason, state=args.state)
            finally:
                client.close()
    except (ValueError, RuntimeError, OSError, BridgeError, BridgeTimeout) as e:
        print(f"recover: {e}", file=sys.stderr)
        return 2
    print(f"loaded {path}")
    return 0


def cmd_operator(args: argparse.Namespace) -> int:
    import json
    import os

    from pipeline import mcp_server
    from pipeline.emu.client import BridgeError, BridgeTimeout
    from pipeline.rom.profile import ProfileError
    from pipeline.run import control

    try:
        with control.operation_lock():
            session = control.session_text()
            meta = control.session_metadata(session)
            os.environ["NUZ_ROM_ID"] = meta["rom_id"]
            if args.operator_cmd == "status":
                result = {"paused": control.operator_state(session).get("paused", False)}
            elif args.operator_cmd == "press":
                if not args.reason.strip():
                    raise ValueError("give a reason for operator input")
                seq = json.loads(args.sequence)
                if not isinstance(seq, list) or not seq or any(
                    not isinstance(step, dict) or not isinstance(step.get("keys"), list)
                    or any(not isinstance(key, str) for key in step["keys"])
                    or any(type(step.get(field, 6)) is not int for field in ("hold", "release"))
                    for step in seq
                ):
                    raise ValueError('expected a JSON sequence such as [{"keys":["Up"],"hold":6,"release":6}]')
                result = mcp_server._press_buttons(seq, operator=True, reason=args.reason.strip())
            else:
                result = control.set_paused(args.operator_cmd == "pause", args.reason,
                                            refresh=mcp_server.operator_snapshot,
                                            force=getattr(args, "force", False))
    except (ValueError, ProfileError, BridgeError, BridgeTimeout, OSError) as e:
        print(f"operator: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 1 if result.get("status") == "failed" or "error" in result else 0


def _merge_table(old: dict | None, new: dict) -> dict:
    merged = {**(old or {}), **new}
    if isinstance((old or {}).get("fields"), dict) or isinstance(new.get("fields"), dict):
        # a None in the fresh find drops the recorded offset (a failed check)
        f = {**((old or {}).get("fields") or {}), **(new.get("fields") or {})}
        merged["fields"] = {k: v for k, v in f.items() if v is not None}
    return merged


# pret constants a vanilla profile needs before any live step (BPEE_vanilla.json, with evidence); a value already
# recorded (e.g. badge_flags from `discover --only flags`) is kept
VANILLA_SEED = ("gen", "badge_flags", "flag_bases", "weather_bits", "run", "move_targets")


def _seed_vanilla_mechanics(prof) -> None:
    from pipeline.rom.profile import load_reference

    ref = load_reference("BPEE_vanilla").mechanics
    for k in VANILLA_SEED:
        prof.mechanics.setdefault(k, ref[k])
    ev = prof.mechanics.setdefault("evidence", [])
    ev += [e for e in ref["evidence"] if e not in ev]


def _record_engine(prof, rom_path: Path) -> None:
    """mechanics.engine from the ROM's RHH header; a different recorded value is kept and reported, never overwritten."""
    from pipeline.rom.identify import rhh_engine

    with open(rom_path, "rb") as f:
        hdr, got = rhh_engine(f.read(0x1000)), prof.mechanics.get("engine")
    if hdr and got and got != hdr:
        print(f"engine: the ROM header reads {hdr}, the profile records {got}; kept {got}", file=sys.stderr)
    elif hdr:
        prof.mechanics["engine"] = hdr


def cmd_tables(args: argparse.Namespace) -> int:
    from pipeline.rom.profile import load_profile, save_profile
    from pipeline.rom.tables import RomTables, discover_tables, from_layout
    from pipeline.world.rom_image import RomImage

    prof = load_profile(args.rom_id)
    roms = sorted((rom_dir(args.rom_id) / "rom").glob("*.gba"))
    if not roms:
        print(f"no .gba in {rom_dir(args.rom_id) / 'rom'}", file=sys.stderr)
        return 2
    rom = RomImage(roms[0])
    if getattr(args, "json", False):
        import json
        from pipeline.rom.tables import tables_json
        print(json.dumps(tables_json(rom, prof), indent=1, ensure_ascii=False))
        return 0
    vanilla = prof.layout == "vanilla"
    if vanilla:
        from pipeline.rom.layout import load_layout
        from pipeline.rom.symbols import parse_sym, sym_file_for

        sym = sym_file_for(prof.sha1)
        found = discover_tables(rom, load_layout(prof), parse_sym(sym.read_text()) if sym else None)
        prof.mechanics.setdefault("engine", "pokeemerald")
        _seed_vanilla_mechanics(prof)
    else:
        _record_engine(prof, roms[0])      # first: an engine past 1.9.3 reads its tables through its layout
        found = discover_tables(rom, profile=prof) if from_layout(prof) else discover_tables(rom)
    missing = [n for n in ("species", "moves", "abilities", "items", "type_chart",
                            *(("tm_moves",) if from_layout(prof) else ())) if n not in found]
    # keep what `extract` added to a table (items.fields, teachableLearnset, evidence) that a fresh find lacks
    prof.rom_tables = {**prof.rom_tables, **{n: _merge_table(prof.rom_tables.get(n), t) for n, t in found.items()}}
    from pipeline.rom.fishing_task import record_fishing
    no_fishing = record_fishing(prof, rom)
    save_profile(prof)
    if no_fishing:
        print(f"fishing messages (sFirstTextPrinter, gTasks) pending: {no_fishing}", file=sys.stderr)
    for name, t in found.items():
        named = f" ({t['named']} named)" if "named" in t else ""
        print(f"{name}: addr {t['addr']} stride {t['stride']} count {t['count']}{named}")
    if "type_chart" in found and not vanilla:   # the Gen 9 diff reads the expansion 21x21 matrix
        diff = RomTables(rom, prof).type_chart_diff_vs_gen9()
        print(f"type chart differs from Gen 9 in {len(diff)} cell(s)")
        for c in diff:
            print(f"  {c['attacker']} -> {c['defender']}: {c['rom']} (gen9 {c['gen9']})")
    if missing:
        print(f"NOT FOUND: {', '.join(missing)}", file=sys.stderr)
        return 1
    return 0


def cmd_extract(args: argparse.Namespace) -> int:
    from pipeline.rom.extract import run_extract

    return run_extract(args.rom_id, args.only)


def cmd_sprites(args: argparse.Namespace) -> int:
    from pipeline.rom.sprites import export_sprites

    path = export_sprites(args.rom_id)
    import json
    c = json.loads(path.read_text())["counts"]
    print(f"{path}: {c['pokemon']} pokemon, {c['trainers']} trainer pics, {c['items']} items, "
          f"{c['undecoded']} undecoded entries")
    return 0


def cmd_wiki(args: argparse.Namespace) -> int:
    from pipeline.rom.wiki import ensure_layout

    root = rom_dir(args.rom_id) / "wiki"
    title = args.rom_id.rsplit("-", 1)[0].replace("-", " ").title()
    created = set(ensure_layout(root, title=title))
    for p in sorted(p for p in root.rglob("*") if p.is_file()):
        print(f"{'created' if p in created else 'kept'}: {p.relative_to(root)}")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    from pipeline.paths import REPO

    dist = REPO / "ui" / "dist"
    if not (dist / "index.html").exists():
        print("build the overlay first: npm --prefix ui ci && npm --prefix ui run build")
        return 2
    run_dir = rom_dir(args.rom_id) / "runs" / args.run_id
    if not run_dir.is_dir():
        print(f"no run folder: {run_dir}")
        return 2
    import uvicorn

    from pipeline.ui.server import create_app

    app = create_app(args.rom_id, args.run_id, replay=args.replay, speed=args.speed, auto_stop=args.auto_stop,
                     dist=dist)
    print(f"overlay: http://127.0.0.1:{args.port}/overlay")
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


def cmd_short(args: argparse.Namespace) -> int:
    from pipeline.shorts.build import ShortError, make_short, parse_time

    try:
        project = make_short(args.rom_id, args.run_id, args.recording, parse_time(args.start), args.length, args.name,
                             hook=args.hook, out=args.out, offset=args.offset)
    except ShortError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(f"project: {project}")
    print(f'check:   hyperframes check "{project}"')
    print(f'render:  hyperframes render "{project}" -o "{project / "renders" / args.name}.mp4"')
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nuz")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("identify", help="identify a ROM by SHA1 and header")
    p.add_argument("rom")
    p.set_defaults(func=cmd_identify)

    from pipeline.rom.discover.core import ALL_STEPS, EXTRA_STEPS

    p = sub.add_parser("discover", help="guided live RAM discovery; writes the ROM profile")
    p.add_argument("rom_id")
    p.add_argument("--layout", default=None, choices=["vanilla", "expansion"])
    p.add_argument("--only", default=None,
                   help=f"comma list of steps: {','.join(ALL_STEPS)} (default: all); "
                        f"plus {','.join(EXTRA_STEPS)} (only via --only)")
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("doctor", help="what each MCP tool needs from the ROM profile, what is missing and "
                                      "which `nuz discover --only <step>` fixes it (report; exit 0)")
    p.add_argument("rom_id")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("onboard", help="create roms/<id>/ for a ROM and write its profile skeleton")
    p.add_argument("rom")
    p.add_argument("--layout", default=None, choices=["vanilla", "expansion"])
    p.add_argument("--auto", action="store_true",
                   help="onboard end to end on test run autoboard-1 (static, launch, intro, discover, story order, "
                        "doctor, report); re-run to resume; writes roms/<id>/onboarding_report.md; "
                        "exit 0 done, 1 stopped, 2 refused (a real run is active, or roms/<id>/ has profile data "
                        "and no onboarding/state.json); not with --layout")
    p.add_argument("--agent", default=None,
                   help="with --auto: agent preset (claude = Claude Code on sonnet, codex = untested) or a command "
                        "template ({mcp_config} {rom_id} {model} {repo}; {model} is gpt-5-codex, the codex preset's; "
                        "for another model write it into the command); "
                        "default: env NUZ_AGENT, then .nuz/agent.json {\"command\": ...}, then claude")
    p.set_defaults(func=cmd_onboard)

    p = sub.add_parser("tables", help="find species/move/ability/item tables and the type chart by name")
    p.add_argument("rom_id")
    p.add_argument("--json", action="store_true",
                   help="print the decoded tables as JSON (read-only; profile untouched)")
    p.set_defaults(func=cmd_tables)

    p = sub.add_parser("extract", help="decode maps, trainers, encounters, scripts, learnsets, species, items, "
                                       "world graph, places and reach from the ROM into roms/<id>/extracted/")
    p.add_argument("rom_id")
    p.add_argument("--only", nargs="+", default=None, metavar="NAME",
                   help="steps to run, plus every step built from their output and the steps they need "
                        "(an unknown name lists the choices)")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("sprites", help="export Pokemon, trainer and item sprites as PNGs "
                                       "into roms/<id>/extracted/sprites/")
    p.add_argument("rom_id")
    p.set_defaults(func=cmd_sprites)

    p = sub.add_parser("wiki", help="create roms/<id>/wiki/ (llm-wiki layout) if missing")
    p.add_argument("rom_id")
    p.set_defaults(func=cmd_wiki)

    p = sub.add_parser("new-run", help="scaffold a run folder with default rules")
    p.add_argument("rom_id")
    p.add_argument("run_id")
    p.add_argument("--story", default=None, help="story id (default: the run id)")
    p.add_argument("--adopt", action="store_true", help="add run.json to an existing run folder")
    p.set_defaults(func=cmd_new_run)

    p = sub.add_parser("recover", help="operator only: load a save state of a run (logged, needs --reason)")
    p.add_argument("rom_id")
    p.add_argument("run_id")
    p.add_argument("--state", default=None, help="state file: a path (relative to the current directory), or a name in the run's saves/ (default: the newest in saves/)")
    p.add_argument("--reason", required=True, help="why; written to the run's recovery event")
    p.set_defaults(func=cmd_recover)

    p = sub.add_parser("ui", help="serve the video overlay (OBS browser source) for a run, live or as a replay")
    p.add_argument("rom_id")
    p.add_argument("run_id")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--replay", action="store_true", help="replay the finished log instead of tailing it live")
    p.add_argument("--speed", type=float, default=10, help="replay speed-up (gaps capped at 5 s)")
    p.add_argument("--auto-stop", action="store_true", help="stop the OBS recording 45 s after an end card (live only)")
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("short", help="cut one moment of a recording into a HyperFrames project for a YouTube Short")
    p.add_argument("rom_id")
    p.add_argument("run_id")
    p.add_argument("recording", type=Path, help="the 1920x1080 OBS recording (only read)")
    p.add_argument("--start", required=True, help="where the clip starts in the recording: SS, MM:SS or H:MM:SS")
    p.add_argument("--length", type=float, required=True, help="seconds, at most 180")
    p.add_argument("--name", required=True, help="project folder name: letters, digits, - and _")
    p.add_argument("--hook", help="headline, at most 48 characters (default: from what happens in the clip)")
    p.add_argument("--out", type=Path, help="folder for the project (default: projects/ beside the recording's folder)")
    p.add_argument("--offset", type=float, default=0.0, help="seconds to show the overlay later (negative: earlier)")
    p.set_defaults(func=cmd_short)

    p = sub.add_parser("check-log", help="is the run's event log complete for the comic writer? (exit 1 on gaps)")
    p.add_argument("rom_id", nargs="?", default=None, help="needed only when several ROMs have this run id")
    p.add_argument("run_id")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_check_log)

    p = sub.add_parser("run-report", help="summarize goal calls, repeated failures and milestones (read-only)")
    p.add_argument("rom_id", nargs="?", default=None, help="needed only when several ROMs have this run id")
    p.add_argument("run_id")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_run_report)

    p = sub.add_parser("operator", help="pause agent input, act manually, and resume the active run")
    operator = p.add_subparsers(dest="operator_cmd", required=True)
    operator.add_parser("status", help="show who can issue input")
    pause = operator.add_parser("pause", help="wait for the current goal and pause agent input")
    resume = operator.add_parser("resume", help="read the current screen and return input to the agent")
    resume.add_argument("--force", action="store_true",
                        help="resume even when the screen reads as unknown (logged as forced)")
    press = operator.add_parser("press", help="send a recorded button sequence while the agent is paused")
    press.add_argument("sequence", help='JSON list of button steps such as [{"keys":["Up"]}]')
    for command in (pause, resume, press):
        command.add_argument("--reason", required=True, help="reason recorded in the active run")
    p.set_defaults(func=cmd_operator)

    p = sub.add_parser("dev", help="test-run cheats (only in an active `pipeline-tests` run): give-item, remove-item, set-money, heal-party, set-party-mon, add-party-mon, set-flag, set-var, set-badges, warp; never inside a battle")
    dsub = p.add_subparsers(dest="dev_cmd", required=True)
    q = dsub.add_parser("give-item", help="add an item to the bag")
    q.add_argument("rom_id")
    q.add_argument("item")
    q.add_argument("qty", nargs="?", type=int, default=1)
    q = dsub.add_parser("remove-item", help="take an item out of the bag (all of it unless --qty)")
    q.add_argument("rom_id")
    q.add_argument("item")
    q.add_argument("--qty", type=int)
    q = dsub.add_parser("set-money", help="set the money")
    q.add_argument("rom_id")
    q.add_argument("amount", type=int)
    q = dsub.add_parser("heal-party", help="full HP and no status for the party, but never for the dead by the rules")
    q.add_argument("rom_id")
    q = dsub.add_parser("set-party-mon", help="outside a battle, rewrite a party member (stats and checksum follow); "
                        "level or exp sets the other, exp-to-next counts down to the next level")
    q.add_argument("rom_id")
    q.add_argument("slot", type=int, help="party slot 0..5")
    q.add_argument("--level", type=int)
    q.add_argument("--exp", type=int)
    q.add_argument("--exp-to-next", type=int, dest="exp_to_next")
    q.add_argument("--hp", type=int)
    q.add_argument("--status", help="none, slp, psn, brn, frz, par, tox or frb")
    q.add_argument("--move", action="append", help="a move name or id, repeat for up to 4 (replaces all moves, full PP)")
    q.add_argument("--item", help="held item name or id, or none")
    q.add_argument("--friendship", type=int, help="0..255; for an Egg the egg cycles left (0 hatches soonest)")
    q = dsub.add_parser("add-party-mon", help="outside a battle, copy a party member into the first empty party slot "
                        "(new personality, nickname = species name)")
    q.add_argument("rom_id")
    q.add_argument("from_slot", type=int, help="party slot 0..5 to copy")
    q.add_argument("--personality", type=lambda v: int(v, 0), help="the copy's personality (0x.. for hex); default random")
    q = dsub.add_parser("set-flag", help="set or clear one event flag")
    q.add_argument("rom_id")
    q.add_argument("flag", type=lambda v: int(v, 0), help="flag number (0x.. for hex)")
    q.add_argument("on", choices=("on", "off"))
    q = dsub.add_parser("set-var", help="set one saved game variable (0x4000 up to the profile's sb1.vars size)")
    q.add_argument("rom_id")
    q.add_argument("var", type=lambda v: int(v, 0), help="variable number (0x.. for hex)")
    q.add_argument("value", type=lambda v: int(v, 0), help="0..65535 (0x.. for hex)")
    q = dsub.add_parser("set-badges", help="own the first N badges and none of the rest")
    q.add_argument("rom_id")
    q.add_argument("count", type=int)
    q = dsub.add_parser("warp", help="on the overworld, load map GROUP.NUM with the player on tile (x, y) through the "
                        "game's own map load (needs `nuz discover <rom> --only load_map`); returns once the map has settled (overworld "
                        "back and the field lock clear, bounded; `settled: false` with a warning when the lock stays)")
    q.add_argument("rom_id")
    q.add_argument("map_group", type=int)
    q.add_argument("map_num", type=int)
    q.add_argument("x", type=int)
    q.add_argument("y", type=int)
    p.set_defaults(func=cmd_dev)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
