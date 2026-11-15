"""Start/stop mGBA with the nuz bridge auto-loaded."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient
from pipeline.paths import REPO, rom_dir

BRIDGE_LUA = REPO / "pipeline" / "bridge" / "bridge.lua"
APPLESCRIPT = Path(__file__).resolve().parent / "load_bridge.applescript"
MGBA_APP = "/Applications/mGBA.app"
SESSION = REPO / ".nuz" / "session.json"
LOG = REPO / ".nuz" / "mgba.log"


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


def start(rom_id: str, run_id: str | None, recover: bool) -> None:
    port = bridge_port()
    if port_in_use(port):
        raise SystemExit(f"port {port} in use: another mGBA/bridge is running (run ./stop.sh)")
    rom = find_rom(rom_id)
    if recover:
        print("recovery load not implemented until M5")

    SESSION.parent.mkdir(parents=True, exist_ok=True)
    mgba = os.environ.get("MGBA")
    if mgba:
        with open(LOG, "ab") as log:
            subprocess.Popen(
                [mgba, "--script", str(BRIDGE_LUA), str(rom)],
                stdout=log, stderr=log, start_new_session=True,
            )
    else:
        subprocess.run(["open", "-a", MGBA_APP, "--args", str(rom)], check=True)
        time.sleep(2.0)
        subprocess.run(["osascript", str(APPLESCRIPT), str(BRIDGE_LUA)], check=True)

    info = wait_for_bridge()
    SESSION.write_text(json.dumps({
        "rom_id": rom_id,
        "run_id": run_id,
        "started_at": datetime.now().isoformat(timespec="seconds"),
    }))
    print(f"bridge up: {info['title']} {info['code']} frame={info['frame']}")


def stop() -> None:
    session = json.loads(SESSION.read_text()) if SESSION.exists() else {}
    rom_id, run_id = session.get("rom_id"), session.get("run_id")
    if rom_id and run_id:
        client = EmuClient(timeout=3.0)
        try:
            client.ping()
            saves = rom_dir(rom_id) / "runs" / run_id / "saves"
            saves.mkdir(parents=True, exist_ok=True)
            path = saves / f"stop-{datetime.now():%Y%m%d-%H%M%S}.ss0"
            client.save_state(str(path))
            print(f"saved {path}")
        except (OSError, BridgeTimeout, BridgeError) as e:
            print(f"skipping save: {e}")
        finally:
            client.close()
    subprocess.run(["osascript", "-e", 'quit app "mGBA"'], check=False)
    if os.environ.get("MGBA"):
        subprocess.run(["pkill", "-f", "--", f"{os.environ['MGBA']} --script"], check=False)
    SESSION.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="launch")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("rom_id")
    s.add_argument("run_id", nargs="?")
    s.add_argument("--recover", action="store_true")
    sub.add_parser("stop")
    a = p.parse_args(argv)
    if a.cmd == "start":
        start(a.rom_id, a.run_id, a.recover)
    else:
        stop()


if __name__ == "__main__":
    main()
