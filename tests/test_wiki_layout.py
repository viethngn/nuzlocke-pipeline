import importlib.util
import json
from pathlib import Path

PLUGIN_CONFIG = Path(
    "/Users/viethnguyen/Documents/pet_projects/berlioz-claude-code-skill/plugins/llm-wiki/"
    "skills/ingest/scripts/config.py"
)

from pipeline.rom.wiki import ensure_layout

EXPECTED = [
    "CLAUDE.md", "templates/page.md", "raw/.gitkeep",
    "wiki/index.md", "wiki/log.md", "wiki/conflicts.md", ".wikirc.json",
    ".wikirc.example.json",
]


def test_layout_creates_all(tmp_path):
    root = tmp_path / "wiki"
    created = ensure_layout(root, title="Test ROM")
    assert sorted(p.relative_to(root).as_posix() for p in created) == sorted(EXPECTED)
    assert all(p.is_file() for p in created)
    assert "Test ROM wiki" in (root / "CLAUDE.md").read_text()
    index = (root / "wiki/index.md").read_text()
    for cat in ("Sources", "Areas", "Bosses", "Puzzles", "Mechanics", "Lessons"):
        assert f"## {cat}" in index
    assert "{{" not in index and "{{" not in (root / "wiki/log.md").read_text()
    assert not (root / ".git").exists()


def test_layout_never_overwrites(tmp_path):
    root = tmp_path / "wiki"
    ensure_layout(root)
    (root / "CLAUDE.md").write_text("mine")
    (root / "wiki/log.md").unlink()
    created = ensure_layout(root)
    assert [p.relative_to(root).as_posix() for p in created] == ["wiki/log.md"]
    assert (root / "CLAUDE.md").read_text() == "mine"


def test_wikirc_content(tmp_path):
    root = tmp_path / "wiki"
    ensure_layout(root)
    cfg = json.loads((root / ".wikirc.json").read_text())
    assert cfg["auto_push"] is False
    assert json.loads((root / ".wikirc.example.json").read_text()) == cfg
    assert "pat" not in json.dumps(cfg).lower() and "token" not in json.dumps(cfg).lower()


def test_wikirc_loads_with_plugin_config(tmp_path):
    import pytest
    if not PLUGIN_CONFIG.exists():
        pytest.skip("llm-wiki plugin not installed")
    spec = importlib.util.spec_from_file_location("wiki_config", PLUGIN_CONFIG)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    root = tmp_path / "wiki"
    ensure_layout(root)
    cfg = mod.load_config(root)
    assert cfg.wiki_root == root.resolve()
    assert cfg.raw_dir == root.resolve() / "raw"
    assert cfg.wiki_dir == root.resolve() / "wiki"
    assert cfg.auto_push is False
    assert cfg.confluence_pat() == "" and cfg.nano_banana_key() == ""


def test_cli_wiki(tmp_path, monkeypatch, capsys):
    from pipeline import cli
    monkeypatch.setattr(cli, "rom_dir", lambda rid: tmp_path / rid)
    (tmp_path / "x-1").mkdir()
    assert cli.main(["wiki", "x-1"]) == 0
    assert (tmp_path / "x-1/wiki/CLAUDE.md").exists()
    assert "created" in capsys.readouterr().out
    assert cli.main(["wiki", "x-1"]) == 0
    assert "kept" in capsys.readouterr().out
