"""Python wrapper around the local @smogon/calc Node service (calc.mjs)."""

from __future__ import annotations

import json
import select
import subprocess
from pathlib import Path

CALC_DIR = Path(__file__).resolve().parent
CALC_SCRIPT = CALC_DIR / "calc.mjs"


class CalcError(Exception):
    pass


class CalcService:
    def __init__(self, type_chart: dict | None = None, timeout: float = 10.0) -> None:
        """`type_chart`: {Attacker: {Defender: mult}} cells to patch over the Gen 9 chart when the
        ROM's chart differs; sent to every (re)started process. `timeout`: seconds to wait for one answer."""
        self._cmd = ["node", str(CALC_SCRIPT)]
        self._timeout = timeout
        self._proc: subprocess.Popen | None = None
        self._next_id = 0
        self._type_chart = type_chart or None

    def _ensure(self) -> subprocess.Popen:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                self._cmd,
                cwd=CALC_DIR,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
            if self._type_chart:
                resp = self._roundtrip({"id": 0, "init": {"typeChart": self._type_chart}})
                if not resp.get("ok"):
                    raise CalcError(resp.get("error", "type chart patch failed"))
        return self._proc

    def _roundtrip(self, req: dict) -> dict:
        proc = self._ensure()
        try:
            proc.stdin.write(json.dumps(req) + "\n")
            proc.stdin.flush()
            if not select.select([proc.stdout], [], [], self._timeout)[0]:
                proc.kill()             # a hung node: the next call starts a fresh process
                self.close()
                raise CalcError(f"the damage calc gave no answer in {self._timeout:g}s; it restarts on the next call")
            line = proc.stdout.readline()
        except (BrokenPipeError, OSError):
            line = ""
        if not line:
            raise ConnectionError("calc process died")
        return json.loads(line)

    def calc(self, attacker: dict, defender: dict, move: dict, field: dict | None = None) -> dict:
        """`field`: {weather, terrain, attackerSide: {reflect, light_screen, aurora_veil, tailwind},
        defenderSide: {...}} using battle-state names (see calc.mjs)."""
        self._next_id += 1
        req = {"id": self._next_id, "attacker": attacker, "defender": defender, "move": move,
               "field": field or {}}
        try:
            resp = self._roundtrip(req)
        except ConnectionError:
            self.close()
            resp = self._roundtrip(req)  # restart once
        if not resp.get("ok"):
            raise CalcError(resp.get("error", "unknown calc error"))
        return resp

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if proc.stdout:
            proc.stdout.close()
