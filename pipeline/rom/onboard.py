from __future__ import annotations

import shutil
import sys
from datetime import date
from pathlib import Path

import yaml

from pipeline import paths
from pipeline.rom.extract.story import slug
from pipeline.rom.identify import identify, known_rom_id
from pipeline.rom.profile import Profile, ProfileError, load_profile, make_fingerprint, save_profile
from pipeline.rom.symbols import load_and_apply

TEMPLATES = Path(__file__).resolve().parent / "templates"


def rom_id_for(info) -> str:
    return known_rom_id(info.sha1) or f"{slug(info.title) or 'rom'}-{info.sha1[:8]}"


def onboard(rom_path: Path, layout: str | None = None) -> str:
    rom_path = Path(rom_path)
    info = identify(rom_path)
    rom_id = rom_id_for(info)
    d = paths.rom_dir(rom_id)
    for sub in ("rom", "extracted", "runs"):
        (d / sub).mkdir(parents=True, exist_ok=True)

    existing = sorted((d / "rom").glob("*.gba"))
    if not existing:
        shutil.copy2(rom_path, d / "rom" / rom_path.name)
        rom_file = d / "rom" / rom_path.name
    elif len(existing) == 1 and identify(existing[0]).sha1 == info.sha1:
        rom_file = existing[0]
    else:
        raise ValueError(f"{d / 'rom'} already contains a different ROM: {existing[0].name}")

    fingerprint = make_fingerprint(rom_file)
    try:
        prof = load_profile(rom_id)
    except ProfileError:
        prof = Profile(rom_id=rom_id, sha1=info.sha1, base="unknown", layout=layout or "vanilla")
    prof.sha1 = info.sha1
    prof.fingerprint = fingerprint
    applied = load_and_apply(prof)
    # the report goes to stderr: stdout stays the rom id for scripts
    if applied is None:
        print("no symbols for this ROM: discovery will decide", file=sys.stderr)
    else:
        print(f"pret symbols: {', '.join(applied) or 'none needed'}", file=sys.stderr)
    save_profile(prof)

    features = d / "hack_features.yaml"
    if not features.exists():
        shutil.copy2(TEMPLATES / "hack_features.yaml", features)
    return rom_id


def new_run(rom_id: str, run_id: str, story: str | None = None, adopt: bool = False) -> Path:
    """Scaffold a run folder and write run.json; adopt=True only adds run.json to an existing folder."""
    from pipeline.run.context import write_run_json

    run = paths.rom_dir(rom_id) / "runs" / run_id
    if adopt:
        if not run.is_dir():
            raise FileNotFoundError(f"no run folder to adopt: {run}")
        if (run / "run.json").exists():
            raise FileExistsError(f"run.json already exists: {run}")
        if not (run / "rules.yaml").exists():
            shutil.copy2(TEMPLATES / "rules.yaml", run / "rules.yaml")
        write_run_json(rom_id, run, story or run_id)
        return run
    if run.exists():
        raise FileExistsError(f"run already exists: {run}")
    run.mkdir(parents=True)
    shutil.copy2(TEMPLATES / "rules.yaml", run / "rules.yaml")
    (run / "run.md").write_text(
        f"# Run {run_id}\n\n- ROM: {rom_id}\n- Run: {run_id}\n"
        f"- Created: {date.today().isoformat()}\n- Rules: rules.yaml\n"
    )
    (run / "events.jsonl").touch()
    (run / "shots").mkdir()
    (run / "saves").mkdir()
    write_run_json(rom_id, run, story or run_id)
    return run
