"""Overlay server (M7 P1 Task 6): WebSocket view push, live tail, replay, sprites, CLI guard."""
import asyncio
import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pipeline.rom.sprites.gfx import read_png_indexed, write_png
from pipeline.ui.server import create_app

FIX = Path(__file__).parent / "fixtures" / "ui"
ROM, RUN = "rom", "run1"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


async def fast_sleep(_):
    await asyncio.sleep(0.01)


async def no_sleep(_):
    await asyncio.sleep(0)


@pytest.fixture
def tree(tmp_path):
    roms = tmp_path / "roms"
    run = roms / ROM / "runs" / RUN
    shutil.copytree(FIX / "run_small", run)
    sprites = roms / ROM / "extracted" / "sprites"
    (sprites / "icons" / "mudkip").mkdir(parents=True)
    shutil.copy(FIX / "sprites.json", sprites / "sprites.json")
    (sprites / "icons" / "mudkip" / "icon-0.png").write_bytes(PNG)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>overlay</html>")
    return roms, run, dist


def _app(tree, **kw):
    roms, _, dist = tree
    kw.setdefault("sleep", fast_sleep)
    return create_app(ROM, RUN, roms=roms, dist=dist, **kw)


def _wait(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


def _ready(app):
    """History read: the loop has sent its first view."""
    _wait(lambda: app.state.ui["sent"] is not None)


def _append(run, ev):
    with open(run / "events.jsonl", "a") as f:
        f.write(json.dumps(ev) + "\n")


def _narration(id_, text):
    return {"id": id_, "t": "2026-12-01T10:05:00.000Z", "type": "narration", "town": "Route 101",
            "map_name": "Route 101", "data": {"text": text, "mood": "hopeful"}, "stream_safe": True}


def _recv_until(ws, pred, n=20):
    for _ in range(n):
        msg = ws.receive_json()
        if pred(msg["view"]):
            return msg["view"]
    raise AssertionError("no matching view")


def _keys(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from _keys(v)
    elif isinstance(x, list):
        for v in x:
            yield from _keys(v)


def test_ws_sends_current_view_on_connect(tree):
    app = _app(tree)
    with TestClient(app) as c:
        _ready(app)
        with c.websocket_connect("/ws") as ws:
            msg = ws.receive_json()
    assert msg["type"] == "view"
    assert msg["view"]["last_id"] == "e000015"
    assert [m["nickname"] for m in msg["view"]["team"]] == ["Pebble", "Gust"]  # from state.json


def test_appended_event_pushes_new_view(tree):
    _, run, _ = tree
    app = _app(tree)
    with TestClient(app) as c:
        _ready(app)
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            _append(run, _narration("e000016", "Onward to Dewford."))
            view = _recv_until(ws, lambda v: v["last_id"] == "e000016")
    assert view["feed"][-1]["text"] == "Onward to Dewford."


def test_reconnect_gets_full_view(tree):
    _, run, _ = tree
    app = _app(tree)
    with TestClient(app) as c:
        _ready(app)
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            _append(run, _narration("e000016", "Onward to Dewford."))
            first = _recv_until(ws, lambda v: v["last_id"] == "e000016")
        with c.websocket_connect("/ws") as ws2:  # OBS refresh
            again = ws2.receive_json()["view"]
    assert again == first


def test_sprites_route_serves_icon(tree):
    with TestClient(_app(tree)) as c:
        r = c.get("/sprites/icons/mudkip/icon-0.png")
        assert c.get("/overlay").text == "<html>overlay</html>"
    assert r.status_code == 200 and r.content == PNG


def test_sprites_route_trims_indexed_icons_only(tree):
    sprites = tree[0] / ROM / "extracted" / "sprites"
    pal = [(i, i, i) for i in range(16)]
    pixels = [[0, 0, 0, 0], [0, 5, 6, 0], [0, 0, 0, 0]]
    (sprites / "front").mkdir()
    for name in ("icons/mudkip/icon-1.png", "front/mudkip.png"):
        write_png(sprites / name, pixels, pal)
    got = tree[1] / "got.png"
    with TestClient(_app(tree)) as c:
        for _ in range(2):  # the second one comes from the trimmed copy
            r = c.get("/sprites/icons/mudkip/icon-1.png")
            assert r.status_code == 200 and r.headers["content-type"] == "image/png"
            got.write_bytes(r.content)
            assert read_png_indexed(got) == ([[5, 6]], pal)
        assert c.get("/sprites/front/mudkip.png").content == (sprites / "front" / "mudkip.png").read_bytes()
        assert c.get("/sprites/sprites.json").content == (sprites / "sprites.json").read_bytes()


def test_sprites_route_refuses_paths_outside_the_folder(tree):
    extracted = tree[0] / ROM / "extracted"
    write_png(extracted / "secret.png", [[1, 1]], [(i, i, i) for i in range(16)])
    with TestClient(_app(tree)) as c:
        for path in ("%2e%2e/secret.png", "icons/%2e%2e/%2e%2e/secret.png", "icons%2f..%2f..%2fsecret.png"):
            assert c.get(f"/sprites/{path}").status_code == 404, path


def test_missing_dist_message(tmp_path, monkeypatch, capsys):
    import pipeline.paths
    from pipeline.cli import main

    monkeypatch.setattr(pipeline.paths, "REPO", tmp_path)
    assert main(["ui", ROM, RUN]) == 2
    assert "npm --prefix ui ci && npm --prefix ui run build" in capsys.readouterr().out


def test_replay_never_auto_stops(tree):
    class FakeStop:
        calls = []

        def check(self, shown_at, now):
            self.calls.append((shown_at, now))
            return False

    stop = FakeStop()
    app = _app(tree, replay=True, auto_stop=True, sleep=no_sleep, stopper=stop)
    with TestClient(app):
        _wait(lambda: app.state.ui["view"]["last_id"] == "e000015")
        end = app.state.ui["view"]["end"]
    assert end is not None  # the badge's end card did show in the replay
    assert stop.calls == []


def test_startup_reads_history_without_card(tree):
    app = _app(tree)  # fixture log: badge, then narration (would show a card if live)
    with TestClient(app) as c:
        _ready(app)
        with c.websocket_connect("/ws") as ws:
            view = ws.receive_json()["view"]
    assert view["header"]["badges"] == 1
    assert view["end"] is None


def test_no_private_keys_sent(tree):
    _, run, _ = tree
    app = _app(tree)
    with TestClient(app) as c:
        _ready(app)
        with c.websocket_connect("/ws") as ws:
            views = [ws.receive_json()["view"]]
            _append(run, _narration("e000016", "Onward."))
            views.append(_recv_until(ws, lambda v: v["last_id"] == "e000016"))
    assert app.state.ui["view"]["_pids"]  # private state exists server-side
    for v in views:
        assert not [k for k in _keys(v) if k.startswith("_")]


def test_broken_state_json_keeps_last_view(tree):
    _, run, _ = tree
    app = _app(tree)
    with TestClient(app) as c:
        _ready(app)
        (run / "state.json").write_text('{"party": [{"species": 258')  # caught mid-rewrite
        time.sleep(0.05)  # a few polls over the broken file
        _append(run, _narration("e000016", "Still here."))
        with c.websocket_connect("/ws") as ws:
            view = _recv_until(ws, lambda v: v["last_id"] == "e000016")
    assert [m["nickname"] for m in view["team"]] == ["Pebble", "Gust"]


def test_bad_event_is_skipped_and_overlay_keeps_going(tree, capsys):
    from pipeline.ui import card
    from pipeline.ui.view import species_lookup
    bad = {"id": "e900001", "type": "encounter", "data": None, "stream_safe": True}
    with pytest.raises(Exception):  # the reducer really does raise on this event
        card.update({}, bad, species_lookup(FIX / "sprites.json"))
    _, run, _ = tree
    app = _app(tree)
    with TestClient(app) as c:
        _ready(app)
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            _append(run, bad)
            _append(run, _narration("e900002", "Still going."))
            view = _recv_until(ws, lambda v: v["last_id"] == "e900002")
    assert view["feed"][-1]["text"] == "Still going."
    assert "e900001" in capsys.readouterr().out


def test_bad_state_party_is_skipped(tree, capsys):
    _, run, _ = tree
    app = _app(tree)
    with TestClient(app) as c:
        _ready(app)
        (run / "state.json").write_text('{"party": null}')
        time.sleep(0.05)  # a few polls over the bad state
        _append(run, _narration("e000016", "Still here."))
        with c.websocket_connect("/ws") as ws:
            view = _recv_until(ws, lambda v: v["last_id"] == "e000016")
    assert [m["nickname"] for m in view["team"]] == ["Pebble", "Gust"]
    assert "state.json" in capsys.readouterr().out
