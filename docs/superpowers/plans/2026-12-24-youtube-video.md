# YouTube Video Implementation Plan

> **For agentic workers:** executed with the user's agent routing: one sub-agent implements a task, another tests it, the
> overseer reviews and commits. Sub-agents do not commit.

**Goal:** a new long-video overlay, a `nuz short` command that builds a HyperFrames project, and recording instead of streaming.

**Architecture:** the Python reducers stay the one source of what is shown. The live server pushes views to the Svelte page;
`pipeline/shorts/` replays the log through the same reducers and writes a HyperFrames project.

**Tech Stack:** Python 3 (stdlib only for new code), FastAPI, Svelte 5, ffmpeg/ffprobe, HyperFrames 0.10.63, GSAP 3.15.0.

**Spec:** `docs/superpowers/specs/2026-12-24-youtube-video-design.md`; layout `docs/superpowers/specs/2026-12-24-youtube-layouts.md`.

## Global Constraints
- The repo is public: no run names, story names or personal paths in code, tests or docs.
- No new Python dependency. New npm dependency: `@fontsource/barlow-semi-condensed` only.
- Nothing is drawn over x 0-1440, y 0-960 of the long page except the end card.
- Never call `nuz` MCP tools or the emulator bridge. Never write into `roms/*/runs/`.
- Text minimum: long 24 px, Short 28 px. No CSS `text-transform: uppercase`.
- `stream_safe: false` events never reach a view.

## Review Focus
1. A recording paired with the wrong run: refuse, do not build a Short with foreign data.
2. A name, hook or reason holding `<`, `&` or quotes: shown as text, never as markup.
3. A project name that already exists or holds `/` or `..`: refuse, never overwrite or escape the folder.
4. A clip starting mid-battle, before any turn, or with null HP / no foe: a sensible frame, no crash, no "null" text.
5. Many quick text changes in one clip: voice parts never overlap or have zero length.

### Task 1: server and data
**Files:** create `pipeline/ui/reduce.py`, `pipeline/ui/icons.py`; modify `pipeline/ui/{server,view,obs,source}.py`,
`pipeline/cli.py` (ui help text), `pipeline/guide.py:101`. Tests: `tests/test_ui_{reduce,icons,obs,server,view}.py`, `tests/test_guide.py`.

**Produces:**
- `reduce.step(view, ep, ev, now, species, live_started=True) -> (view, ep)`: apply, card.update, episode.on_event, moved out of
  `server.reduce` (which keeps its try/except and log line). Drops `stream_safe: false`.
- `reduce.public(x)`: `server._public`, moved.
- `source.ts(ev) -> float | None`: `_ts`, made public.
- `icons.trim_icon(src: Path, dst: Path) -> tuple[int, int]`: writes the icon cropped to its non-transparent box
  (`read_png_indexed` / `write_png`; index 0 is transparent), returns its size. An empty icon is copied whole.
- `FeedItem.mon = {nickname, species, icon} | None` on every feed item; set for death, catch and evolution (evolution: the new
  species, if the event carries an id; else None).
- `GET /sprites/icons/<slug>/<file>.png` serves the trimmed icon (trimmed once into a temp dir); an icon that cannot be read is
  served as it is; no path escapes the sprites folder. Other `/sprites/` files unchanged.
- `AutoStop` calls `stop_record()`, message "OBS auto stop failed (…); stop the recording by hand".
- Guide line: "see you next episode" in place of "see you next stream" (the guide's size budget still holds).

- [ ] implement · [ ] tests: step equals the old reduce on the fixture log; unsafe event ignored; trim size and pixels; route
  serves trimmed, falls back, refuses `..`; mon on death/catch, None on narration; `stop_record` called once · [ ] commit

### Task 2: long overlay page
**Files:** modify `ui/src/{App.svelte,main.ts,view.ts,sample-view.json}`, `ui/src/panels/{Header,TeamBar,DecisionCard,Feed,HpBar,Sprite,EndCard}.svelte`,
`ui/package.json`; create `ui/src/panels/{VoiceBox,Moment,DamageBar}.svelte`. Tests: `ui/src/**/*.test.ts`.

**Consumes:** Task 1's `FeedItem.mon` and trimmed icons (any natural size). `header.cap: number | null`.
**Produces in `view.ts`:** `currentSay(view) -> {id: string | null, text: string, action: string | null} | null`,
`isLethal(ours, foeMax) -> boolean`, `ordinal(n) -> string`, `iconScale(w, h, box) -> number` (largest whole number ≥ 1 that fits).
`?sample=battle|area|start|death|badge|end` previews (plus `&result=won|lost`).

- [ ] implement to the layout reference and mockup · [ ] tests: helpers; null HP; dead slot; no spoiler text; moment shows 8 s for a new
  item but not for one already there on load; feed omits the voiced item; end card has no "stream" and no seat text ·
  [ ] screenshots of all states compared with the mockup · [ ] commit

### Task 3: clip timeline (after Task 1)
**Files:** create `pipeline/shorts/__init__.py`, `pipeline/shorts/timeline.py`. Test: `tests/test_shorts_timeline.py`.

**Produces:** `clip_frames(events, run_json, species, t0: float, length: float) -> list[dict]`, each
`{"start": float, "view": dict, "moment": dict | None}`; `t0` is the clip's start in epoch seconds.
- First frame starts at 0 and holds everything up to `t0`. Then one frame per change, starts strictly increasing, `< length`.
- Same-instant events collapse into one frame. `last_id` is dropped and never makes a frame. `episode.tick` runs so the 60 s fallback works.
- `moment` is the newest death or badge feed item for 8 s after its event, then None (its end makes a frame).
- An event with no readable time takes the previous event's. A malformed event is skipped.

- [ ] implement · [ ] tests for each line above, plus a mid-battle start · [ ] commit

### Task 4: Shorts project builder and command (after Task 3)
**Files:** create `pipeline/shorts/page.py`, `pipeline/shorts/build.py`, `pipeline/shorts/short.css`; modify `pipeline/cli.py`.
Tests: `tests/test_shorts_page.py`, `tests/test_shorts_build.py`.

**Produces:**
- `page.pages(text) -> list[str]` (≤ 215 characters each, cut at sentence ends, a longer sentence at a space).
- `page.default_hook(frame) -> str`; `page.render(frames, length, hook, icon) -> str` = the composition `compositions/overlay.html`,
  `icon(url) -> (src, w, h) | None`; `page.index(length) -> str` = root `index.html` with `<video id="game" data-has-audio="true">`.
- `build.parse_time(text) -> float` (`SS`, `MM:SS`, `H:MM:SS`, fractions); `build.probe(path) -> Recording(start, duration, width, height)`;
  `build.make_short(rom_id, run_id, recording, start, length, name, hook=None, out=None, offset=0.0, roms=ROMS) -> Path`;
  `build.ShortError(ValueError)`, printed by the CLI with exit code 2.
- Project: `index.html`, `compositions/overlay.html`, `assets/{game.mp4,fonts/*.woff2,icons/*.png}`, `hyperframes.json`, `meta.json`, `package.json`.
  Built in a temp folder beside the target and renamed at the end, so a failure leaves nothing.
- Fonts come from `ui/node_modules/@fontsource/`; if missing, the error says `npm --prefix ui ci`.
- Seekable only: `class="clip"`, stable ids, one paused GSAP timeline per composition; no timers, fetches or CSS transitions.

- [ ] implement · [ ] tests: every refusal in the spec leaves no folder; escaping; voice parts never overlap; ids unique; a real
  ffmpeg cut of a generated 1920×1080 video gives 960×640 with sound · [ ] `hyperframes check` passes on a built project · [ ] commit

### Task 5: guide and decisions (overseer)
`git mv docs/streaming.md docs/recording.md` and rewrite; `docs/handover.md`; `docs/decision-log.md`.

### Task 6: real check, then one review cycle
December recording: a visible event in the picture against its log time. An older run with battles: every state renders.
