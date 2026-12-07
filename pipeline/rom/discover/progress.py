"""Live ``roms/<id>/discovery.json`` written by ``nuz discover`` (UI contract, spec §9)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Progress:
    def __init__(self, path: Path, rom_id: str):
        self.path = Path(path)
        self.rom_id = rom_id
        self.started = _now()
        self.steps: list[dict] = []
        self.question: dict | None = None
        self._write()

    def _entry(self, name: str) -> dict:
        for e in self.steps:
            if e["name"] == name:
                return e
        e = {"name": name, "status": "pending", "found": [], "evidence": []}
        self.steps.append(e)
        return e

    def _write(self) -> None:
        data = {"rom_id": self.rom_id, "started": self.started, "updated": _now(),
                "steps": self.steps, "question": self.question}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        os.replace(tmp, self.path)

    def plan(self, names: list[str]) -> None:
        for n in names:
            self._entry(n)
        self._write()

    def start(self, step: str) -> None:
        self._entry(step).update(status="running", started=_now())
        self._write()

    def done(self, step: str, before, after) -> None:
        """``before``/``after`` are Found states; ``found`` lists symbols the step added or moved."""
        found, evidence = [], []
        for name, sym in after.symbols.items():
            old = before.symbols.get(name)
            if old is None or (old.addr, old.size) != (sym.addr, sym.size):
                found.append(name)
                evidence.extend(f"{name}: {x}" for x in sym.evidence)
        self._entry(step).update(status="done", ended=_now(), found=found, evidence=evidence)
        self._write()

    def failed(self, step: str, error) -> None:
        self._entry(step).update(status="failed", ended=_now(),
                                 error=str(error) or type(error).__name__)
        self.question = None
        self._write()

    def pending(self, step: str, reason: str) -> None:
        """The step ran (or could not start) and found nothing: still pending, with why."""
        self._entry(step).update(status="pending", ended=_now(), reason=reason)
        self._write()

    def skipped(self, step: str, reason: str | None = None) -> None:
        self._entry(step).update(status="skipped", ended=_now(), **({"reason": reason} if reason else {}))
        self._write()

    def asking(self, step: str, text: str) -> None:
        self.question = {"step": step, "text": text, "asked": _now()}
        self._write()

    def answered(self) -> None:
        self.question = None
        self._write()
