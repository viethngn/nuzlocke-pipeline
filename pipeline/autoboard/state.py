"""Resumable onboarding state: roms/<id>/onboarding/state.json (phases done, attempts, notes, agent setting)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pipeline import paths


@dataclass
class State:
    rom_id: str
    done: list[str] = field(default_factory=list)
    attempts: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    agent: str | None = None

    @staticmethod
    def path(rom_id: str) -> Path:
        return paths.rom_dir(rom_id) / "onboarding" / "state.json"

    @classmethod
    def load(cls, rom_id: str) -> "State":
        f = cls.path(rom_id)
        return cls(rom_id, **json.loads(f.read_text())) if f.exists() else cls(rom_id)

    def save(self) -> None:
        f = self.path(self.rom_id)
        f.parent.mkdir(parents=True, exist_ok=True)
        data = {k: v for k, v in asdict(self).items() if k != "rom_id"}
        f.write_text(json.dumps(data, indent=1) + "\n")
