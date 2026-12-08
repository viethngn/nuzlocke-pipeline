"""Writers for `roms/<id>/extracted/`: atomic JSON files and the extraction report."""
from __future__ import annotations

import json
import os
from pathlib import Path

from pipeline.paths import rom_dir


def extracted_dir(rom_id: str) -> Path:
    return rom_dir(rom_id) / "extracted"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def write_json(rom_id: str, name: str, data) -> Path:
    path = extracted_dir(rom_id) / f"{name}.json"
    _atomic_write(path, json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    return path


class AnchorCheckFailed(Exception):
    """A step's anchor check failed: its json is not written (the old one stays); `nuz extract` exits non-zero."""


class Report:
    def __init__(self) -> None:
        self.tables: dict[str, dict] = {}
        self.confirmations: list[str] = []
        self.undecoded_items: list[tuple[str, int, str]] = []
        self.checks: list[tuple[str, bool | None, str]] = []    # ok None: not applicable yet (its owner named)
        self.notes: list[str] = []

    def table(self, name: str, info: dict) -> None:
        self.tables[name] = info

    def needs_confirmation(self, text: str) -> None:
        self.confirmations.append(text)

    def undecoded(self, kind: str, addr: int, detail: str) -> None:
        self.undecoded_items.append((kind, addr, detail))

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append((name, bool(ok), detail))

    def not_applicable(self, name: str, owner: str, why: str) -> None:
        """A check that cannot run yet: `owner` is what fills its input (a live discover step, a later task)."""
        self.checks.append((name, None, f"{why}; owner: {owner}"))

    def note(self, text: str) -> None:
        self.notes.append(text)

    def render(self) -> str:
        out = ["# Extraction report", "", "## Needs confirmation", ""]
        out += [f"- {c}" for c in self.confirmations] or ["- nothing"]
        out += ["", "## Checks", ""]
        out += [f"- {'N/A' if ok is None else 'PASS' if ok else 'FAIL'} {n}" + (f": {d}" if d else "")
                for n, ok, d in self.checks] or ["- none"]
        out += ["", "## Notes", ""]
        out += [f"- {n}" for n in self.notes] or ["- none"]
        out += ["", "## Tables", ""]
        for name, info in self.tables.items():
            out.append(f"### {name}")
            for k, v in info.items():
                if k == "evidence":
                    out += [f"- evidence: {e}" for e in v]
                else:
                    out.append(f"- {k}: {v}")
            out.append("")
        if not self.tables:
            out += ["- none", ""]
        out += ["## Undecoded", ""]
        out += [f"- {k} @ {addr:#010x}: {d}" for k, addr, d in self.undecoded_items] or ["- nothing"]
        return "\n".join(out) + "\n"

    def write(self, rom_id: str) -> Path:
        path = extracted_dir(rom_id) / "extraction_report.md"
        _atomic_write(path, self.render())
        return path
