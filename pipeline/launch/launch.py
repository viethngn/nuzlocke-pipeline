"""Start/stop mGBA with the nuz bridge auto-loaded."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import socket
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient
from pipeline.paths import REPO, rom_dir

BRIDGE_LUA = REPO / "pipeline" / "bridge" / "bridge.lua"
MGBA_DEFAULT = "/Applications/mGBA.app/Contents/MacOS/mGBA"
SESSION = REPO / ".nuz" / "session.json"
LOG = REPO / ".nuz" / "mgba.log"
CALC_DIR = REPO / "pipeline" / "calc"


def bridge_port() -> int:
    return int(os.environ.get("NUZ_BRIDGE_PORT", 8888))


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def find_rom(rom_id: str) -> Path:
    d = rom_dir(rom_id) / "rom"
    roms = sorted(d.glob("*.gba")) if d.is_dir() else []
    if len(roms) != 1:
        raise SystemExit(f"expected exactly one .gba in {d} (found {len(roms)}); unknown rom id {rom_id!r}?")
    return roms[0]


def mgba_binary() -> str:
    return os.environ.get("MGBA", MGBA_DEFAULT)


def supports_script_flag(binary: str) -> bool:
    """mGBA 0.11+ (nightly) has --script; 0.10.x does not."""
    try:
        out = subprocess.run([binary, "--help"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "--script" in out.stdout + out.stderr


def wait_for_bridge(timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < deadline:
        client = EmuClient(timeout=2.0)
        try:
            return client.ping()
        except (OSError, BridgeTimeout, BridgeError) as e:
            last = e
        finally:
            client.close()
        time.sleep(0.5)
    raise SystemExit(f"bridge did not answer within {timeout:.0f}s (last error: {last})")


def ensure_calc_deps() -> None:
    """Install the Node calc service's dependencies once (npm ci) if node_modules is missing."""
    if (CALC_DIR / "node_modules").is_dir():
        return
    npm = shutil.which("npm")
    if npm is None:
        print("warning: npm not found; skipping calc setup (run `npm ci --prefix pipeline/calc` later)")
        return
    print("installing calc dependencies (npm ci --prefix pipeline/calc)...")
    r = subprocess.run([npm, "ci", "--prefix", str(CALC_DIR)], check=False)
    if r.returncode != 0:
        print("warning: npm ci failed; the damage calculator will be unavailable")


def run_battery(rom: Path, rom_id: str, run_id: str) -> Path:
    """The run's own battery save: the game's in-game SAVE lands here, in the run's git-ignored saves/ folder.
    The file next to the ROM is shared by every run of the ROM, so no run writes it (item 82)."""
    shared = rom.with_suffix(".sav")
    battery = rom_dir(rom_id) / "runs" / run_id / "saves" / shared.name
    if not battery.exists() and shared.exists():    # first start of this run: begin from a copy of what is there
        battery.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(battery, "xb") as f:          # x: never overwrites a run's file
                f.write(shared.read_bytes())
        except FileExistsError:
            pass
    return battery


def battery_save() -> Path | None:
    """The battery save file of the running session's run (set by start), or None (no run id: the shared file)."""
    path = _read_session().get("battery_save")
    return Path(path) if path else None


def check_run(rom_id: str, run_id: str) -> None:
    """Refuse a run id with no run.json (a typo would start mGBA and log under default rules); creates nothing."""
    runs = rom_dir(rom_id) / "runs"
    run = runs / run_id
    if (run / "run.json").is_file():
        return
    if run.is_dir():
        raise SystemExit(f"run {run_id!r} has no run.json: uv run nuz new-run {rom_id} {run_id} --adopt")
    known = sorted(p.parent.name for p in runs.glob("*/run.json"))
    close = difflib.get_close_matches(run_id, known, n=3, cutoff=0.5)
    raise SystemExit(f"no run {run_id!r} for {rom_id}" + (f" (did you mean {', '.join(close)}?)" if close else "")
                     + f"; to start a new one: uv run nuz new-run {rom_id} {run_id}")


def start(rom_id: str, run_id: str | None, recover: bool, reason: str | None = None) -> None:
    from pipeline.run.control import operation_lock

    with operation_lock():
        _start(rom_id, run_id, recover, reason)


def _start(rom_id: str, run_id: str | None, recover: bool, reason: str | None) -> None:
    port = bridge_port()
    if port_in_use(port):
        raise SystemExit(f"port {port} in use: another mGBA/bridge is running (run ./stop.sh)")
    rom = find_rom(rom_id)
    if run_id:
        check_run(rom_id, run_id)
    ensure_calc_deps()
    if recover and not (run_id and reason and reason.strip()):
        raise SystemExit("--recover needs a run id and --reason TEXT")

    SESSION.parent.mkdir(parents=True, exist_ok=True)
    mgba = mgba_binary()
    executable = shutil.which(mgba)
    emulator_sha256 = None
    if executable:
        with open(executable, "rb") as binary:
            emulator_sha256 = hashlib.file_digest(binary, "sha256").hexdigest()
    auto = supports_script_flag(mgba)
    battery = run_battery(rom, rom_id, run_id) if run_id else None
    # mGBA's savegamePath option: the battery save is read from and written to the run's own saves/ folder
    opts = ["-C", f"savegamePath={battery.parent}"] if battery else []
    cmd = [mgba, *opts, "--script", str(BRIDGE_LUA), str(rom)] if auto else [mgba, *opts, str(rom)]
    with open(LOG, "ab") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=log, start_new_session=True)
    if not auto:
        print(
            f"{mgba} has no --script flag (mGBA < 0.11). Load the bridge by hand:\n"
            f"  Tools > Scripting... > File > Load script... > {BRIDGE_LUA}\n"
            "waiting up to 5 minutes for the bridge..."
        )

    try:
        info = wait_for_bridge(20.0 if auto else 300.0)
        if recover:
            from pipeline.run.context import run_dir
            from pipeline.run.saves import recover as do_recover

            client = EmuClient()
            try:
                restored = do_recover(client, run_dir(rom_id, run_id), reason)
            except (ValueError, RuntimeError, OSError, BridgeError, BridgeTimeout) as e:
                raise SystemExit(f"recover: {e}") from e
            finally:
                client.close()

        tmp = SESSION.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "rom_id": rom_id,
            "run_id": run_id,
            "pid": proc.pid,
            "port": port,
            "started_at": datetime.now().isoformat(timespec="seconds"),
            **({"battery_save": str(battery)} if battery else {}),
            **({"emulator_sha256": emulator_sha256} if emulator_sha256 else {}),
        }))
        os.replace(tmp, SESSION)
    except BaseException:  # A failed start never advertises the new emulator to the player.
        proc.terminate()
        raise
    print(f"bridge up: {info['title']} {info['code']} frame={info['frame']}")
    if recover:
        print(f"recovered from {restored}")


def _read_session() -> dict:
    try:
        session = json.loads(SESSION.read_text())
    except (OSError, ValueError) as e:      # missing, empty or half-written: still stop the emulator
        if SESSION.exists():
            print(f"ignoring unreadable {SESSION.name}: {e}")
        return {}
    return session if isinstance(session, dict) else {}


def _kill_mgba(pid) -> None:
    """Kill the mGBA this project started: the session's pid when that process is still mGBA, else any process
    whose command line runs this checkout's bridge script. Never every mGBA on the machine."""
    if isinstance(pid, int):
        cmdline = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True,
                                 check=False).stdout
        if mgba_binary() in cmdline:
            try:
                os.kill(pid, 15)
                return
            except OSError:
                pass
    subprocess.run(["pkill", "-f", "--", f"--script {BRIDGE_LUA}"], check=False)


def stop() -> None:
    from pipeline.run.control import operation_lock
    from pipeline.run.saves import save_stop_checkpoint

    with operation_lock():
        session = _read_session()
        rom_id, run_id = session.get("rom_id"), session.get("run_id")
        if rom_id and run_id:
            client = EmuClient(port=session.get("port"), timeout=3.0)
            try:
                client.ping()
                path = save_stop_checkpoint(client, rom_dir(rom_id) / "runs" / run_id)
                print(f"saved {path}")
            except (ValueError, RuntimeError, OSError, BridgeTimeout, BridgeError) as e:
                print(f"skipping save: {e}")
            finally:
                client.close()
        _kill_mgba(session.get("pid"))
        SESSION.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="launch")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("rom_id")
    s.add_argument("run_id", nargs="?")
    s.add_argument("--recover", action="store_true")
    s.add_argument("--reason", default=None, help="required with --recover; logged in the run")
    sub.add_parser("stop")
    a = p.parse_args(argv)
    if a.cmd == "start":
        start(a.rom_id, a.run_id, a.recover, a.reason)
    else:
        stop()


if __name__ == "__main__":
    main()
