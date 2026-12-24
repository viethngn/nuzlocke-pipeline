"""`nuz short`: refusals, the recording's clock, and a real cut of a small generated recording."""
import array
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

import pytest

from pipeline.cli import main
from pipeline.rom.sprites.gfx import write_png
from pipeline.shorts import build
from pipeline.shorts.build import FONTS, Recording, ShortError, make_short, parse_time, probe

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed")
needs_fonts = pytest.mark.skipif(not build.FONTSOURCE.is_dir(), reason="ui/node_modules not installed")
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc).timestamp()


def _event(n, at, kind, **data):
    return {"id": f"e{n:06d}", "t": datetime.fromtimestamp(T0 + at, timezone.utc).isoformat(), "type": kind,
            "data": data, "stream_safe": True}


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A tiny ROM folder and stand-in fonts; the recording's place is `raw/`, so projects go to `projects/`."""
    run = tmp_path / "roms" / "rom" / "runs" / "run1"
    run.mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"story": "testsea", "attempt": 1}))
    party = [{"personality": 11, "species": 7, "nickname": "Bramble", "level": 9}]
    events = [_event(1, -50, "party_change", party=party), _event(2, 1, "narration", text="Onward, then.")]
    (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    icons = tmp_path / "roms" / "rom" / "extracted" / "sprites" / "icons" / "wobblefin"
    icons.mkdir(parents=True)
    write_png(icons / "icon-0.png", [[0, 0, 0, 0], [0, 1, 1, 0], [0, 1, 1, 0], [0, 0, 0, 0]], [(0, 0, 0), (200, 40, 40)])
    (icons.parent.parent / "sprites.json").write_text(json.dumps(
        {"pokemon": {"7": {"name": "Wobblefin", "icon": ["icons/wobblefin/icon-0.png"]}}}))
    for f in FONTS:
        (tmp_path / "fonts" / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "fonts" / f).write_bytes(b"font")
    monkeypatch.setattr(build, "FONTSOURCE", tmp_path / "fonts")
    (tmp_path / "raw").mkdir()
    return tmp_path


@pytest.fixture
def fake(tree, monkeypatch):
    """No ffmpeg: a recording of 100 s that starts at T0, and a cut that does nothing."""
    monkeypatch.setattr(build.shutil, "which", lambda tool: f"/bin/{tool}")
    monkeypatch.setattr(build, "probe", lambda path: Recording(T0, 100.0, 1920, 1080))
    monkeypatch.setattr(build, "_tool", lambda *args: "")
    return tree


def _make(tree, recording="clip.mp4", start=0.0, length=5.0, name="demo", **kw):
    return make_short("rom", kw.pop("run", "run1"), tree / "raw" / recording, start, length, name, roms=tree / "roms", **kw)


def _files(tree):
    return sorted(tree.rglob("*"))


def _voice_start(project):
    return float(re.search(r'id="voice-1"[^>]*data-start="([^"]+)"', (project / "compositions/overlay.html").read_text())[1])


# times

@pytest.mark.parametrize("raw, want", [("7", 7), ("7.25", 7.25), ("90", 90), ("12:34", 754), ("1:02:03.5", 3723.5)])
def test_parse_time(raw, want):
    assert parse_time(raw) == pytest.approx(want)


@pytest.mark.parametrize("raw", ["", "-5", "1:75", "1:2:3:4", "abc", "1:", "1e3", " 5"])
def test_parse_time_refuses(raw):
    with pytest.raises(ShortError):
        parse_time(raw)


# refusals

@pytest.mark.parametrize("kw, rec, says", [
    ({}, (T0, 100.0, 1280, 720), "1280x720"),
    ({"start": 96}, None, "outside"),
    ({"start": 200}, None, "outside"),
    ({"start": -1}, None, "outside"),
    ({"length": 180.5}, (T0, 999.0, 1920, 1080), "180"),
    ({"length": 0}, None, "length"),
    ({"length": float("nan")}, None, "length"),
    ({"hook": "x" * 49}, None, "48"),
    ({}, (T0 + 5000, 100.0, 1920, 1080), "wrong run"),
    ({}, (T0 - 5000, 100.0, 1920, 1080), "wrong run"),
    ({}, (None, 100.0, 1920, 1080), "start time"),
    ({"run": "nope"}, None, "event log"),
    ({"name": "../demo"}, None, "name"),
    ({"name": "a/b"}, None, "name"),
    ({"name": ""}, None, "name"),
])
def test_refusal_leaves_nothing_behind(fake, monkeypatch, kw, rec, says):
    if rec:
        monkeypatch.setattr(build, "probe", lambda path: Recording(*rec))
    before = _files(fake)
    with pytest.raises(ShortError, match=says):
        _make(fake, **kw)
    assert _files(fake) == before


def test_missing_ffmpeg_and_fonts_are_refused(fake, monkeypatch):
    before = _files(fake)
    monkeypatch.setattr(build.shutil, "which", lambda tool: None)
    with pytest.raises(ShortError, match="ffmpeg is not installed"):
        _make(fake)
    monkeypatch.setattr(build, "FONTSOURCE", fake / "nowhere")
    with pytest.raises(ShortError, match="npm --prefix ui ci"):
        _make(fake)
    assert _files(fake) == before


def test_failed_cut_leaves_no_project(fake, monkeypatch):
    def broken(*args):
        if args[0] == "ffmpeg":
            raise ShortError("ffmpeg failed: no space")
        return ""
    monkeypatch.setattr(build, "_tool", broken)
    with pytest.raises(ShortError, match="no space"):
        _make(fake)
    assert list((fake / "projects").iterdir()) == []


def test_existing_project_is_untouched(fake):
    project = fake / "projects" / "demo"
    project.mkdir(parents=True)
    (project / "index.html").write_text("mine")
    before = _files(fake)
    with pytest.raises(ShortError, match="already exists"):
        _make(fake)
    assert _files(fake) == before and (project / "index.html").read_text() == "mine"


@pytest.mark.parametrize("stories, shown, cls", [
    ("stories:\n  - id: testsea\n    title: The Long Way Home\n", "The Long Way Home", "story long"),
    ("stories:\n  - id: testsea\n    title: Salt Road\n", "Salt Road", "story"),
    ("stories:\n  - id: other\n    title: Salt Road\n", "testsea", "story"),
    (None, "testsea", "story"),
])
def test_run_line_shows_the_story_title_else_its_id(fake, stories, shown, cls):
    if stories:
        (fake / "roms" / "rom" / "stories.yaml").write_text(stories)
    html = (_make(fake) / "compositions" / "overlay.html").read_text()
    assert re.search(r'id="run-1".*?<span class="([^"]*)"[^>]*>([^<]*)</span>', html).groups() == (cls, shown)


# clock

def test_offset_moves_the_overlay_later(fake):
    assert _voice_start(_make(fake, name="a")) == pytest.approx(1)
    assert _voice_start(_make(fake, name="b", offset=2.5)) == pytest.approx(3.5)
    assert _voice_start(_make(fake, name="c", start=0.5, offset=-0.25, out=fake / "else")) == pytest.approx(0.25)
    assert (fake / "else" / "c").is_dir()


def _record(path, *extra, size="1920x1080", sound=False):
    """Two seconds: red where the game is, blue outside it."""
    audio = ("-f", "lavfi", "-i", "sine=frequency=440:duration=2") if sound else ()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=red:size={size}:rate=5:duration=2", *audio,
                    "-vf", "drawbox=x=1440:w=480:h=1080:color=blue:t=fill,drawbox=y=960:w=1920:h=120:color=blue:t=fill",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", *extra, str(path)],
                   check=True, stdin=subprocess.DEVNULL)
    return path


@pytest.fixture
def tokyo(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@needs_ffmpeg
def test_start_time_from_creation_time_then_from_the_file_name(tmp_path, tokyo):
    named = "2026-12-01 19-00-00"  # 10:00 UTC
    tagged = _record(tmp_path / "2020-01-01 00-00-00.mp4", "-metadata", "creation_time=2026-12-01T10:00:00Z", size="320x180")
    plain = _record(tmp_path / f"{named}.mp4", size="320x180")
    unknown = _record(tmp_path / "clip.mp4", size="320x180")
    assert probe(tagged) == Recording(T0, 2.0, 320, 180)
    assert probe(plain).start == T0
    assert probe(unknown).start is None


@needs_ffmpeg
def test_a_file_that_is_no_video_is_refused(tmp_path):
    (tmp_path / "x.mp4").write_text("not a video")
    for path in (tmp_path / "x.mp4", tmp_path / "missing.mp4"):
        with pytest.raises(ShortError):
            probe(path)


# real build

@needs_ffmpeg
@pytest.mark.parametrize("sound", [True, False])
def test_real_build(tree, sound):
    recording = _record(tree / "raw" / "clip.mp4", "-metadata", "creation_time=2026-12-01T10:00:00Z", sound=sound)
    before = recording.read_bytes()
    project = _make(tree, start=0.5, length=1.0)

    assert project == tree / "projects" / "demo" and list(project.parent.iterdir()) == [project]
    assert recording.read_bytes() == before and list(recording.parent.iterdir()) == [recording]
    files = {str(p.relative_to(project)) for p in project.rglob("*") if p.is_file()}
    assert files == {"index.html", "compositions/overlay.html", "assets/game.mp4", "hyperframes.json", "meta.json",
                     "package.json", "assets/icons/wobblefin-icon-0.png", *(f"assets/fonts/{Path(f).name}" for f in FONTS)}
    overlay = (project / "compositions/overlay.html").read_text()
    assert 'src="assets/icons/wobblefin-icon-0.png" width="96" height="96"' in overlay  # 2 px of art in a 96 px box
    assert _voice_start(project) == pytest.approx(0.5)

    game = project / "assets/game.mp4"
    streams = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", str(game)],
        capture_output=True, check=True).stdout)
    assert float(streams["format"]["duration"]) == pytest.approx(1.0, abs=0.25)
    assert {s["codec_type"]: s.get("width") for s in streams["streams"]} == {"video": 960, "audio": None}
    assert next(s["height"] for s in streams["streams"] if s["codec_type"] == "video") == 640

    def raw(*args):
        return subprocess.run(["ffmpeg", "-v", "error", "-i", str(game), *args, "-"], capture_output=True, check=True,
                              stdin=subprocess.DEVNULL).stdout
    rgb = raw("-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24")
    assert min(rgb[0::3]) > 200 and max(rgb[2::3]) < 60  # only the game area
    pcm = array.array("h", raw("-vn", "-f", "s16le", "-c:a", "pcm_s16le"))
    assert (max(pcm) > 1000) is sound


@needs_fonts
def test_the_installed_fonts_have_the_expected_files():
    assert [f for f in FONTS if not (build.FONTSOURCE / f).is_file()] == []


# command

def test_command_exit_codes(fake, monkeypatch, capsys):
    monkeypatch.setattr(build, "make_short", partial(make_short, roms=fake / "roms"))
    args = ["short", "rom", "run1", str(fake / "raw" / "clip.mp4"), "--length", "5", "--name", "demo", "--start"]
    assert main([*args, "0:00"]) == 0
    assert str(fake / "projects" / "demo") in capsys.readouterr().out
    assert main([*args, "0:00"]) == 2  # exists now
    assert "already exists" in capsys.readouterr().err
    assert main([*args, "soon"]) == 2
