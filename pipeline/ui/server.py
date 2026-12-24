"""Overlay server: reduce a run's events into the view and push it to every page over a WebSocket (M7 P1)."""
from __future__ import annotations

import asyncio
import contextlib
import json
import time
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from pipeline.paths import REPO, ROMS
from pipeline.run.context import story_title
from pipeline.ui import card, episode
from pipeline.ui.obs import AutoStop
from pipeline.ui.source import LiveTail, load_events, replay_schedule
from pipeline.ui.view import apply, new_view, species_lookup, with_state

POLL_S = 0.25
REPLAY_HOLD_S = 10


def _public(x):
    """Drop private keys ("_pids", "_keep") at every depth before sending."""
    if isinstance(x, dict):
        return {k: _public(v) for k, v in x.items() if not k.startswith("_")}
    if isinstance(x, list):
        return [_public(v) for v in x]
    return x


def create_app(rom_id: str, run_id: str, *, replay: bool = False, speed: float = 10, auto_stop: bool = False,
               roms: Path = ROMS, dist: Path = REPO / "ui" / "dist", clock=time.monotonic,
               sleep=asyncio.sleep, stopper: AutoStop | None = None) -> FastAPI:
    rom = Path(roms) / rom_id
    run_dir = rom / "runs" / run_id
    sprites = rom / "extracted" / "sprites"
    sjson = sprites / "sprites.json"
    sp = species_lookup(sjson) if sjson.exists() else (lambda sid: (f"#{sid}", None))
    run_json = json.loads((run_dir / "run.json").read_text()) if (run_dir / "run.json").exists() else {}
    stopper = (stopper or AutoStop()) if auto_stop and not replay else None  # never in replay

    title = story_title(rom, run_json.get("story", ""))
    s = {"view": new_view(run_json, sp, title), "ep": episode.new_episode(), "sent": None}
    clients: set[WebSocket] = set()

    def reduce(ev: dict, now: float, live_started: bool) -> None:
        if ev.get("stream_safe") is False:
            return
        try:  # one malformed event must not kill the background task
            v = apply(s["view"], ev, sp)
            v["card"] = card.update(v["card"], ev, sp)
            s["ep"], s["view"] = episode.on_event(s["ep"], v, ev, now, sp, live_started)
        except Exception as e:
            print(f'overlay: skipped {ev.get("id") if isinstance(ev, dict) else "event"} ({type(e).__name__})')

    def merge_state(state: dict) -> None:
        try:
            s["view"] = with_state(s["view"], state, sp)
        except Exception as e:
            print(f"overlay: skipped state.json ({type(e).__name__})")

    async def broadcast() -> None:
        out = _public(s["view"])
        if out == s["sent"]:
            return
        s["sent"] = out
        msg = {"type": "view", "view": out}
        for ws in list(clients):
            try:
                await ws.send_json(msg)
            except Exception:
                clients.discard(ws)

    async def run_live() -> None:
        tail = LiveTail(run_dir)
        for ev in tail.read_new():  # history: counts, but never shows an old end card
            reduce(ev, clock(), live_started=False)
        state = tail.read_state()
        if state is not None:
            merge_state(state)
        while True:
            for ev in tail.read_new():
                reduce(ev, clock(), live_started=True)
            state = tail.read_state()
            if state is not None:
                merge_state(state)
            s["ep"], s["view"] = episode.tick(s["ep"], s["view"], clock())
            if stopper is not None:
                stopper.check(episode.card_shown_at(s["ep"]), clock())
            await broadcast()
            await sleep(POLL_S)

    async def run_replay() -> None:
        events = load_events(run_dir / "events.jsonl") if (run_dir / "events.jsonl").exists() else []
        for delay, ev in replay_schedule(events, speed):
            await sleep(delay)
            shown = episode.card_shown_at(s["ep"])
            reduce(ev, clock(), live_started=True)
            s["ep"], s["view"] = episode.tick(s["ep"], s["view"], clock())
            await broadcast()
            now_shown = episode.card_shown_at(s["ep"])
            if now_shown is not None and now_shown != shown:
                await sleep(REPLAY_HOLD_S)  # let the end card be seen

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(run_replay() if replay else run_live())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(lifespan=lifespan)

    @app.get("/overlay")
    def overlay():
        return FileResponse(Path(dist) / "index.html")

    if (Path(dist) / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=Path(dist) / "assets"), name="assets")
    if sprites.is_dir():
        app.mount("/sprites", StaticFiles(directory=sprites), name="sprites")

    @app.websocket("/ws")
    async def ws_view(ws: WebSocket):
        await ws.accept()
        clients.add(ws)
        try:
            await ws.send_json({"type": "view", "view": _public(s["view"])})
            while True:
                await ws.receive_text()  # keeps the socket open; the page sends nothing
        except WebSocketDisconnect:
            pass
        finally:
            clients.discard(ws)

    app.state.ui = s  # for tests
    return app
