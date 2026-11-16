"""Per-ROM llm-wiki layout (unstructured knowledge: docs, puzzle answers, tips, lessons).

Templates are adapted from the llm-wiki plugin (berlioz-claude-code-skill/plugins/llm-wiki,
skills/create-wiki/templates/). The wiki root has no repo of its own: ingest/lint run
`git -C <root>`, which resolves to this repository (D-093: ROM facts are never copied into pages).
"""
from __future__ import annotations

import json
from pathlib import Path

TEMPLATES = Path(__file__).parent / "templates"

WIKIRC = {
    "wiki_root": ".",
    "raw_dir": "raw",
    "wiki_dir": "wiki",
    "auto_commit": True,
    "auto_push": False,
}


def _render(name: str, title: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8").replace("{{ title }}", title)


def ensure_layout(root: Path, title: str = "ROM") -> list[Path]:
    """Create the wiki layout under `root`; only missing files are written. Returns created files."""
    wikirc = json.dumps(WIKIRC, indent=2) + "\n"
    files = {
        "CLAUDE.md": _render("CLAUDE.md", f"{title} wiki"),
        "templates/page.md": _render("page.md", title),
        "raw/.gitkeep": "",
        "wiki/index.md": _render("index.md", f"{title} wiki"),
        "wiki/log.md": _render("log.md", f"{title} wiki"),
        "wiki/conflicts.md": _render("conflicts.md", f"{title} wiki"),
        ".wikirc.json": wikirc,
        ".wikirc.example.json": wikirc,
    }
    created = []
    for rel, text in files.items():
        path = root / rel
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        created.append(path)
    return created
