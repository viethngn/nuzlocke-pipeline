"""Test-run cheats as MCP tools (`dev_*`, the `nuz dev` gate) and screenshot / press_buttons on a profile with no symbols."""
import json

import pytest

from pipeline import dev, mcp_server, paths
from pipeline.launch import launch
from pipeline.rom.profile import Profile
from test_dev import ITEMS, Client, profile


@pytest.fixture
def session(tmp_path, monkeypatch, real_active_run):
    """An active run of rom1 with the given story; the MCP server talks to a fake bridge."""
    monkeypatch.setattr(launch, "SESSION", tmp_path / "session.json")
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    monkeypatch.setenv("NUZ_ROM_ID", "rom1")
    monkeypatch.setattr(dev, "load_items", lambda rom_id: ITEMS)
    c = Client()
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (c, profile(), None))
    mcp_server._ctx.clear()

    def make(story):
        d = tmp_path / "roms" / "rom1" / "runs" / "r1"
        d.mkdir(parents=True, exist_ok=True)
        (d / "run.json").write_text(json.dumps({"story": story, "status": "active"}))
        launch.SESSION.write_text(json.dumps({"rom_id": "rom1", "run_id": "r1"}))
        return c, d
    yield make
    mcp_server._ctx.clear()


def test_dev_tool_refused_outside_a_test_run(session):
    c, d = session("tides")
    out = mcp_server.dev_give_item("Potion")
    assert out["result"] == "refused" and "real runs never cheat" in out["reason"]
    assert c.writes == [] and not (d / "events.jsonl").exists()


def test_dev_tool_logs_a_cheat_on_a_test_run(session):
    c, d = session("pipeline-tests")
    out = mcp_server.dev_give_item("Potion", 3)
    assert out["result"] == "done" and out["qty"] == 3 and c.writes
    ev = [json.loads(x) for x in (d / "events.jsonl").read_text().splitlines()]
    assert [e["data"]["what"] for e in ev if e["type"] == "cheat"] == ["give-item"]


def test_every_nuz_dev_cheat_is_a_dev_tool():
    from pipeline import cli
    sub = next(a for a in cli.build_parser()._subparsers._group_actions[0].choices["dev"]._actions
               if a.dest == "dev_cmd")
    for name in sub.choices:
        fn = getattr(mcp_server, "dev_" + name.replace("-", "_"))
        assert fn.__doc__.startswith("[dev] ") and "test runs only" in fn.__doc__.lower()


class BareClient:
    """A bridge on a ROM whose profile reads no RAM yet: the fingerprint, screenshots and key presses only."""
    def __init__(self, fp: bytes):
        self.fp, self.pressed, self.port = fp, [], None

    def read_many(self, rs):
        return [self.fp[:n] for _, n in rs]

    def screenshot(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x89PNG fake")
        return path

    def press(self, steps):
        self.pressed += steps
        return 1234

    def close(self):
        pass


def test_screenshot_and_press_buttons_work_on_a_skeleton_profile(tmp_path, monkeypatch, real_active_run):
    fp = bytes(range(64))
    skel = Profile(rom_id="rom1", sha1="", base="unknown", layout="vanilla",
                   fingerprint={"offset": 0x100000, "hex": fp.hex()})       # as `nuz onboard` writes it: no symbols
    c = BareClient(fp)
    monkeypatch.setattr(launch, "SESSION", tmp_path / "session.json")
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(mcp_server, "rom_dir", lambda rid: tmp_path / "roms" / rid)
    monkeypatch.setenv("NUZ_ROM_ID", "rom1")
    monkeypatch.setattr(mcp_server, "load_profile", lambda rid: skel)
    monkeypatch.setattr(mcp_server, "EmuClient", lambda port=None: c)
    monkeypatch.setattr(mcp_server, "find_rom", lambda rid: "rom.gba")
    monkeypatch.setattr(mcp_server, "RomImage", lambda path: None)
    d = tmp_path / "roms" / "rom1" / "runs" / "r1"
    d.mkdir(parents=True)
    (d / "run.json").write_text(json.dumps({"story": "pipeline-tests", "status": "active"}))
    launch.SESSION.write_text(json.dumps({"rom_id": "rom1", "run_id": "r1"}))
    mcp_server._ctx.clear()
    try:
        shot = mcp_server.screenshot("title screen")
        assert isinstance(shot, list) and shot[0]["status"] == "done", shot
        out = mcp_server.press_buttons([{"keys": ["A"]}])
        assert out.get("frame") == 1234 and "error" not in out, out
        assert [s.keys for s in c.pressed] == [("A",)]
    finally:
        mcp_server._ctx.clear()
