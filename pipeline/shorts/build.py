"""`nuz short`: one moment of a recording -> a HyperFrames project (footage, timed overlay, fonts, icons)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from pipeline.paths import REPO, ROMS
from pipeline.run.context import story_title
from pipeline.shorts import page
from pipeline.shorts.timeline import clip_frames
from pipeline.ui.icons import trim_icon
from pipeline.ui.source import load_events, ts
from pipeline.ui.view import species_lookup

MAX_LENGTH_S = 180
MAX_HOOK = 48
FONTSOURCE = REPO / "ui" / "node_modules" / "@fontsource"
FONTS = [f"{family}/files/{family}-latin-{weight}-normal.woff2"
         for family, weight in (("silkscreen", 400), ("silkscreen", 700),
                                ("barlow-semi-condensed", 500), ("barlow-semi-condensed", 700))]
HYPERFRAMES = "npx --yes hyperframes@0.10.63"


class ShortError(ValueError):
    pass


class Recording(NamedTuple):
    start: float | None  # epoch seconds; None when neither the file nor its name tells
    duration: float
    width: int
    height: int


def parse_time(text: str) -> float:
    """SS, MM:SS or H:MM:SS, with fractions, in seconds."""
    parts = text.split(":")
    if not re.fullmatch(r"(\d+:){0,2}\d+(\.\d+)?", text, re.ASCII) or any(float(p) >= 60 for p in parts[1:]):
        raise ShortError(f"not a time: {text!r} (use SS, MM:SS or H:MM:SS)")
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total


def _tool(*args: str) -> str:
    if not shutil.which(args[0]):
        raise ShortError(f"{args[0]} is not installed (brew install ffmpeg)")
    done = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if done.returncode:
        raise ShortError(f"{args[0]} failed: {done.stderr.strip() or done.returncode}")
    return done.stdout


def _started(created: str | None, stem: str) -> float | None:
    try:
        t = datetime.fromisoformat(created or "")
        return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        pass
    m = re.search(r"\d{4}-\d\d-\d\d \d\d-\d\d-\d\d", stem)  # OBS's file name, local time
    try:
        return datetime.strptime(m[0], "%Y-%m-%d %H-%M-%S").timestamp() if m else None
    except ValueError:
        return None


def probe(path: Path) -> Recording:
    path = Path(path).absolute()
    if not path.is_file():
        raise ShortError(f"no recording: {path}")
    info = json.loads(_tool("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "format=duration:format_tags=creation_time:stream=width,height", "-of", "json", str(path)))
    fmt, streams = info.get("format") or {}, info.get("streams")
    if not streams or "duration" not in fmt:
        raise ShortError(f"not a finished video: {path}")
    return Recording(_started((fmt.get("tags") or {}).get("creation_time"), path.stem), float(fmt["duration"]),
                     streams[0]["width"], streams[0]["height"])


def make_short(rom_id: str, run_id: str, recording: Path, start: float, length: float, name: str,
               hook: str | None = None, out: Path | None = None, offset: float = 0.0, roms: Path = ROMS) -> Path:
    """Build `<out>/<name>/` and return it. Raises ShortError; then nothing is left behind."""
    recording = Path(recording).absolute()
    out = Path(out) if out else recording.parent.parent / "projects"
    target = out / name
    rom = Path(roms) / rom_id
    run_dir = rom / "runs" / run_id
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ShortError(f"bad project name {name!r}: letters, digits, - and _ only")
    if target.exists():
        raise ShortError(f"project already exists: {target}")
    if not 0 < length <= MAX_LENGTH_S:
        raise ShortError(f"length must be over 0 and at most {MAX_LENGTH_S} seconds")
    if hook and len(hook) > MAX_HOOK:
        raise ShortError(f"hook is {len(hook)} characters, at most {MAX_HOOK} fit")
    if not (run_dir / "events.jsonl").is_file():
        raise ShortError(f"no event log in {run_dir}")
    fonts = [FONTSOURCE / f for f in FONTS]
    if not all(f.is_file() for f in fonts):
        raise ShortError("fonts are missing: run npm --prefix ui ci")
    if not shutil.which("ffmpeg"):
        raise ShortError("ffmpeg is not installed (brew install ffmpeg)")
    rec = probe(recording)
    if (rec.width, rec.height) != (1920, 1080):
        raise ShortError(f"recording is {rec.width}x{rec.height}, not 1920x1080")
    if start < 0 or start + length > rec.duration:
        raise ShortError(f"clip {start:g}-{start + length:g} s is outside the recording ({rec.duration:.1f} s)")
    if rec.start is None:
        raise ShortError("unknown start time: no creation_time in the file and no 'YYYY-MM-DD HH-MM-SS' in its name")
    clock = rec.start - offset  # a later overlay = an earlier point of the log
    events = load_events(run_dir / "events.jsonl")
    if not any(clock <= (ts(ev) or 0) <= clock + rec.duration for ev in events):
        raise ShortError(f"run {run_id} has no events during this recording: wrong run?")

    extracted = rom / "extracted"
    sjson = extracted / "sprites" / "sprites.json"
    species = species_lookup(sjson) if sjson.exists() else (lambda sid: (f"#{sid}", None))
    run_json = run_dir / "run.json"
    run = json.loads(run_json.read_text()) if run_json.exists() else {}
    run["story"] = story_title(rom, run.get("story", "")) or run.get("story", "")
    frames = clip_frames(events, run, species, clock + start, length)

    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{name}-", dir=out) as tmp:
        project = Path(tmp) / name
        for d in ("compositions", "assets/fonts", "assets/icons"):
            (project / d).mkdir(parents=True)
        done: dict[str, tuple[str, int, int] | None] = {}

        def icon(url: str) -> tuple[str, int, int] | None:
            if url not in done:
                src = extracted / url.lstrip("/")
                rel = f"assets/icons/{src.parent.name}-{src.name}"
                try:
                    done[url] = (rel, *trim_icon(src, project / rel))
                except Exception as e:  # an unreadable icon: an empty box, not a lost Short
                    print(f"short: icon {url} left out ({type(e).__name__})")
                    done[url] = None
            return done[url]

        (project / "compositions" / "overlay.html").write_text(page.render(frames, length, hook, icon))
        (project / "index.html").write_text(page.index(length))
        for f in fonts:
            shutil.copy(f, project / "assets" / "fonts")
        for file, data in _project_files(name).items():
            (project / file).write_text(json.dumps(data, indent=2) + "\n")
        sound = _tool("ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                      "-of", "csv=p=0", str(recording)).strip()
        # the page's video always has sound for HyperFrames, so a silent recording gets a silent track
        silence = () if sound else ("-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo")
        _tool("ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(recording), *silence, "-t", f"{length:.3f}",
              "-vf", "crop=1440:960:0:0,scale=960:640:flags=neighbor", "-c:v", "libx264", "-crf", "16",
              "-preset", "fast", "-g", "60", "-pix_fmt", "yuv420p", "-c:a", "aac",
              str(project / "assets" / "game.mp4"))
        project.rename(target)
    return target


def _project_files(name: str) -> dict[str, dict]:
    return {
        "package.json": {"name": name, "private": True, "type": "module",
                         "scripts": {"dev": f"{HYPERFRAMES} preview", "check": f"{HYPERFRAMES} check",
                                     "render": f"{HYPERFRAMES} render"}},
        "meta.json": {"id": name, "name": name,
                      "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")},
        "hyperframes.json": {"$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                             "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
                             "paths": {"blocks": "compositions", "components": "compositions/components",
                                       "assets": "assets"},
                             "media": {"autoProxy": True}},
    }
