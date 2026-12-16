# M7 P1 Twitch Overlay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `uv run nuz ui <rom> <run>` serves a transparent 1920×1080 OBS overlay (run header, team bar, decision card,
reasoning feed, episode end card) built from a run's files, live or as a replay, and can stop the OBS stream after an
episode's goodbye.

**Architecture:** Python owns all event logic: pure reducers in `pipeline/ui/` turn events and `state.json` into one
small JSON view; a FastAPI server pushes the whole view over a WebSocket on every change. A Svelte page in `ui/` only
draws the view. Sources (live tail, replay) and the OBS stopper are separate units with injected clocks.

**Tech Stack:** Python 3 (uv), FastAPI + uvicorn, obsws-python, pytest; Svelte 5 + Vite + TypeScript (Node 26).

**Spec:** `docs/superpowers/specs/2026-12-15-m7-p1-twitch-overlay-design.md` (decisions D-582..D-584). Read it first.

## Global Constraints

- The server only reads run files: never writes under `roms/`, never talks to the bridge or the MCP server.
- An event with `stream_safe: false` is dropped before any reducer. `shot` and `save` paths never enter the view.
- A trainer's `battle_start.data.opponent` list never enters the view (spoiler); only the foe now out.
- No run, story or nickname from real runs in committed files (D-581: public repo). Fixtures use invented names.
- Tools stay ROM-independent: no hack-specific code. Species names and icons come from
  `roms/<rom>/extracted/sprites/sprites.json` `pokemon[str(species_id)]` → `name`, `icon[0]` (e.g.
  `icons/mudkip/icon-0.png`), served under `/sprites/`.
- Timings: replay default speed 10, gaps after speed capped at 5 s; end card fallback 60 s after a trigger with no
  goodbye; replay holds a shown end card 10 s; auto stop 45 s after the card shows; live poll every 250 ms; the
  client reconnects every 2 s.
- Port default 8765. OBS: `localhost:4455`, password from env `OBS_WS_PASSWORD`, never logged.
- New deps in `pyproject.toml` `dependencies`: `fastapi`, `uvicorn`, `obsws-python`. Dev: `httpx` (TestClient).
- CodeGraph: run `codegraph explore "<names>"` before grep/reading code.

## The view (the contract between every task)

```jsonc
{
  "header": {"story": "str", "attempt": 1, "episode": 3, "badges": 2, "cap": 21, "cap_lifted": false,
             "deaths": 0, "caught": 7, "goal": "str|null", "area": "str|null"},
  "team": [{"nickname": "str", "species": "str", "icon": "/sprites/icons/x/icon-0.png|null", "level": 12,
            "hp": 30, "max_hp": 41, "status": "par|null"}],
  "card": {"mode": "battle", "ours": {"nickname", "species", "icon", "level", "hp", "max_hp"} | null,
           "foe": {"species", "icon", "level", "hp_pct": 0-100|null} | null,
           "rows": [{"move": "str", "min": 38.0, "max": 45.2, "ko": "str|null", "chosen": true}],
           "action": "str|null",      // non-move turns: "switch to X", "threw Poké Ball", "ran", "used Potion"
           "foe_max": 36.0,           // max of preview.theirs maxPct, null if none
           "reason": "str|null"}
        | {"mode": "area", "area": "str|null",
           "encounter": {"species", "icon", "outcome": "caught|fainted|fled|ran|open", "nickname": "str|null"} | null},
  "feed": [{"id": "e000123", "kind": "narration|decision|catch|evolution|badge|death|run_end",
            "text": "str", "mood": "str|null"}],   // newest last, at most 30
  "end": null | {"episode": 3, "result": "badge|won|lost", "badge": 3, "catches": ["nick"],
                 "deaths": [{"nickname", "species", "icon"}], "team": [...same as team...],
                 "goodbye": "str|null"},
  "last_id": "e000123|null"
}
```

## Review Focus

1. A `state.json` caught mid-rewrite or missing → the live server keeps the last good view, no crash (Task 4 test).
2. A half-written last line in `events.jsonl` → skipped until complete, never parsed twice (Task 4 test).
3. A species id missing from `sprites.json` → `species` is `"#<id>"`, `icon` null, nothing raises (Task 1 test).
4. OBS refresh mid-stream → the new socket gets the current full view at once (Task 6 test).
5. Server restarted after a badge → no end card at start; the first `goal_start` keeps it hidden (Task 3 test).

---

### Task 1: Core view reducer (header, team, feed, filter)

**Files:**
- Create: `pipeline/ui/__init__.py`, `pipeline/ui/view.py`
- Modify: `pyproject.toml` (deps above)
- Test: `tests/test_ui_view.py`, fixture `tests/fixtures/ui/run_small/` (`events.jsonl`, `run.json`, `state.json`)
  and `tests/fixtures/ui/sprites.json` (3 species: 258 Mudkip, 263 Zigzagoon, 252 Treecko)

**Interfaces:**
- Produces:
  - `Species = Callable[[int], tuple[str, str | None]]` — id → (name, icon URL)
  - `def species_lookup(sprites_json: Path) -> Species`
  - `def new_view(run_json: dict, species: Species) -> dict` (the view above; `card` = `{"mode":"area","area":None,"encounter":None}`, `end` None)
  - `def apply(view: dict, event: dict, species: Species) -> dict` (returns a new dict; leaves `card` and `end` untouched: the server sets them with Tasks 2 and 3)
  - `def with_state(view: dict, state: dict, species: Species) -> dict` (live: team, badges, cap, area from `state.json`)
- Consumes: nothing from other tasks.

- [ ] **Step 1: Write the failing tests** — `test_stream_unsafe_event_dropped` (an event with `stream_safe: false` changes nothing but `last_id` stays), `test_counts_deaths_not_faints` (`death` → deaths 1; `faint` and `whiteout` → 0), `test_caught_counts_catch_events`, `test_badge_sets_badges_cap_episode` (`badge {badge: 2, new_cap: 21}` → badges 2, cap 21, episode 3), `test_goal_shows_only_worth_showing_tools` (`goal_start` `travel_to` with `args.place` "Dewford Town" → goal "travel to Dewford Town"; `press_buttons` → goal unchanged), `test_team_from_party_change_then_decision_hp` (party_change sets members/order/level; a later decision `context.state.party` `hp "12/41"`, `status 64` → hp 12, max_hp 41, status "par"), `test_team_hp_from_battle_start_by_personality`, `test_feed_keeps_narration_reasoned_decisions_and_milestones` (narration kept with mood; decision kinds `battle_turn`, `step`, `interact`, `party_order`, `press_buttons`, `advance_dialog`, `answer_prompt` dropped; a `catch` line names the nickname and species), `test_feed_caps_at_30`, `test_unknown_species_falls_back` (id 9999 → `"#9999"`, icon None), `test_with_state_sets_team_and_cap` (state party with `species`, `nickname`, `level`, `hp`, `max_hp`, `status 0`; `level_cap_lifted` set → cap_lifted True), `test_view_has_no_paths` (no `shot`/`save`/`saves/` text in `json.dumps(view)`).
- [ ] **Step 2: Run** `uv run pytest tests/test_ui_view.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement** in `pipeline/ui/view.py`. Status text via `pipeline.battle.state.decode_status(status)["name"]` when status is truthy. Worth-showing goal tools: `travel_to`, `walk_to`, `find_encounter`, `heal_at_center`, `buy`, `grind`, `catch`. Decision feed text: `f"{kind}: {reason}"` with `kind` spaced (`learn_move` → "learn move"). Area from the event's `town` / `map_name`.
- [ ] **Step 4: Run** `uv run pytest tests/test_ui_view.py -q` → PASS.
- [ ] **Step 5: Commit** `git add pipeline/ui tests/test_ui_view.py tests/fixtures/ui pyproject.toml uv.lock && git commit -m "M7 P1: overlay view reducer"`.

### Task 2: Decision card reducer

**Files:**
- Create: `pipeline/ui/card.py`
- Test: `tests/test_ui_card.py` (builds its events inline)

**Interfaces:**
- Produces: `def update(card: dict, event: dict, species: Callable[[int], tuple[str, str | None]]) -> dict` (the same `Species` shape as Task 1; declare the type locally)
- Consumes: nothing else.

- [ ] **Step 1: Write the failing tests** — `test_battle_start_switches_to_battle_mode_without_foe_team` (trainer `battle_start` with 3 opponents → mode battle, `foe` None, no opponent species anywhere in the card), `test_turn_rows_and_chosen_move` (`preview.mine` 2 moves, `action {move: 1}` → rows min/max/ko copied, row 1 chosen; `foe_max` = max of `preview.theirs[].maxPct`), `test_status_moves_have_no_range` (a row with `status: true` → min/max None), `test_reason_from_preceding_battle_turn_decision` (decision kind `battle_turn` reason "Two hits" then `turn` → reason "Two hits"; `turn.data.reason` never used), `test_foe_from_decision_enemy` (`context.state.enemy[0]` species 129 lv 7 hp "21/21" → foe species name, level 7, hp_pct 100), `test_non_move_actions_are_one_line` (`{switch: ...}`, `{run: true}`, `{ball: ...}`, `{item: ...}` → `action` text, rows kept from preview), `test_battle_end_back_to_area`, `test_area_card_tracks_encounter_outcome` (`encounter` area "Route 101" species 263 → outcome "open"; `encounter_end` outcome fainted → "fainted"; `catch` with nickname → "caught" with nickname), `test_map_enter_new_area_resets_encounter`.
- [ ] **Step 2: Run** `uv run pytest tests/test_ui_card.py -q` → FAIL.
- [ ] **Step 3: Implement** `update` in `pipeline/ui/card.py`. Keep the last `battle_turn` decision's reason and enemy in the battle card until the next `turn` consumes them. Area encounters keyed by `data.area_id`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "M7 P1: decision card reducer"` (stage only these files).

### Task 3: Episode end card

**Files:**
- Create: `pipeline/ui/episode.py`
- Test: `tests/test_ui_episode.py`

**Interfaces:**
- Produces:
  - `def new_episode() -> dict` (private state: pending trigger, since, episode tallies)
  - `def on_event(ep: dict, view: dict, event: dict, now: float, species: Callable[[int], tuple[str, str | None]], live_started: bool = True) -> tuple[dict, dict]` → (ep, view with `end` set or cleared). `view` is the already-reduced view (Task 1), read for team and badges; `species` resolves a death's species id.
  - `def tick(ep: dict, view: dict, now: float) -> tuple[dict, dict]` (the 60 s fallback)
  - `def card_shown_at(ep: dict) -> float | None` (for replay hold and auto stop)
- Consumes: the view shape.

- [ ] **Step 1: Write the failing tests** — `test_badge_then_narration_shows_card_with_goodbye` (badge 3, then narration "See you next stream" → `end.result` "badge", `badge` 3, `episode` 3, goodbye text), `test_events_between_trigger_and_narration_do_not_cancel` (badge, dialogue, goal_end, narration → card shown), `test_fallback_after_60s` (badge at t=0, `tick` at 59.9 → None, at 60 → card with goodbye None), `test_run_end_won_and_lost` (`run_end {status: "won"}` → result won, episode = badges+1; `"lost"` → lost), `test_episode_tallies_reset_per_episode` (catch A, death B, badge 1, catch C, badge 2 → card 2 catches [C], deaths []), `test_next_goal_start_hides_card`, `test_card_shown_at_is_the_show_time`, `test_replayed_history_never_shows_a_card_when_live_started_false` (Review Focus 5: events read on live startup pass `live_started=False`; tallies still count).
- [ ] **Step 2: Run** `uv run pytest tests/test_ui_episode.py -q` → FAIL.
- [ ] **Step 3: Implement** in `pipeline/ui/episode.py`; `end.team` copies `view["team"]`; a death's nickname is `data.nickname`, its species and icon come from `species(data.species)`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "M7 P1: episode end card"`.

### Task 4: Run sources (live tail and replay)

**Files:**
- Create: `pipeline/ui/source.py`
- Test: `tests/test_ui_source.py` (tmp dirs)

**Interfaces:**
- Produces:
  - `class LiveTail(run_dir: Path)`: `.read_new() -> list[dict]` (complete new lines since the last call, by byte offset; drops nothing else), `.read_state() -> dict | None` (parsed `state.json` if its mtime changed and it parses, else None)
  - `def replay_schedule(events: list[dict], speed: float = 10, max_gap: float = 5) -> list[tuple[float, dict]]` → (delay before this event in seconds, event)
  - `def load_events(path: Path) -> list[dict]` (skips a trailing partial line)
- Consumes: nothing.

- [ ] **Step 1: Write the failing tests** — `test_read_new_returns_only_new_complete_lines` (write 2 lines + a partial; read → 2; finish the partial; read → 1), `test_read_state_none_when_unchanged_or_broken` (missing → None; valid → dict; unchanged mtime → None; truncated JSON → None), `test_replay_schedule_speed_and_gap_cap` (events 10 s and 600 s apart at speed 10 → delays 0, 1.0, 5.0), `test_replay_schedule_bad_timestamps_get_zero_delay`.
- [ ] **Step 2: Run** `uv run pytest tests/test_ui_source.py -q` → FAIL.
- [ ] **Step 3: Implement** with the stdlib only (`t` is ISO 8601 with `Z`).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "M7 P1: live tail and replay schedule"`.

### Task 5: OBS auto stop

**Files:**
- Create: `pipeline/ui/obs.py`
- Test: `tests/test_ui_obs.py`

**Interfaces:**
- Produces: `class AutoStop(connect: Callable[[], Any] | None = None, delay: float = 45, log=print)`:
  `.check(shown_at: float | None, now: float) -> bool` (calls `connect().stop_stream()` once per shown card, at
  `now - shown_at >= delay`; returns True when it called). Default `connect` builds
  `obsws_python.ReqClient(host="localhost", port=4455, password=os.environ.get("OBS_WS_PASSWORD"), timeout=3)`.
- Consumes: nothing.

- [ ] **Step 1: Write the failing tests** — `test_stops_once_after_delay` (fake client; 44.9 → no call; 45 → one call; 60 → still one), `test_new_card_stops_again`, `test_no_card_no_call`, `test_unreachable_obs_logs_and_returns_false` (connect raises → no raise, one log line without the password).
- [ ] **Step 2: Run** `uv run pytest tests/test_ui_obs.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "M7 P1: OBS auto stop"`.

### Task 6: Server and `nuz ui` command

**Files:**
- Create: `pipeline/ui/server.py`
- Modify: `pipeline/cli.py` (`cmd_ui` + an `ui` sub-parser in `build_parser`)
- Test: `tests/test_ui_server.py` (FastAPI `TestClient`, tmp run dir from `tests/fixtures/ui/run_small`)

**Interfaces:**
- Consumes: Tasks 1-5 as declared.
- Produces: `def create_app(rom_id: str, run_id: str, *, replay: bool = False, speed: float = 10, auto_stop: bool = False, roms: Path = ROMS, dist: Path = REPO / "ui" / "dist", clock=time.monotonic, sleep=asyncio.sleep) -> FastAPI`. Routes: `GET /overlay` (dist `index.html`), static `/assets` from dist, static `/sprites` from `roms/<rom>/extracted/sprites`, `WS /ws` (sends `{"type": "view", "view": view}` on connect and on every change). CLI: `nuz ui <rom_id> <run_id> [--port 8765] [--replay] [--speed 10] [--auto-stop]`; exits 2 with "build the overlay first: npm --prefix ui ci && npm --prefix ui run build" when `dist/index.html` is missing.

- [ ] **Step 1: Write the failing tests** — `test_ws_sends_current_view_on_connect`, `test_appended_event_pushes_new_view` (append a narration line to the tmp `events.jsonl`; next message's feed ends with it), `test_reconnect_gets_full_view` (Review Focus 4), `test_sprites_route_serves_icon`, `test_missing_dist_message` (CLI returns 2 and prints the build command), `test_replay_never_auto_stops` (fake AutoStop never called with `replay=True`), `test_startup_reads_history_without_card` (live start on a log ending in a badge → `end` None).
- [ ] **Step 2: Run** `uv run pytest tests/test_ui_server.py -q` → FAIL.
- [ ] **Step 3: Implement.** One background task per app: live — every 250 ms `read_new()` + `read_state()`, reduce (`view.apply`, then `view["card"] = card.update(...)`, then `episode.on_event`), `episode.tick`, `AutoStop.check` when enabled, broadcast if the view changed; replay — walk `replay_schedule`, sleep each delay, reduce, and after a card shows sleep 10 s more. History present at live start is reduced with `live_started=False`. Use `uvicorn.run(app, host="127.0.0.1", port=port)` in `cmd_ui`.
- [ ] **Step 4: Run** `uv run pytest tests/test_ui_server.py -q` → PASS, then `uv run pytest -q` → no new failures.
- [ ] **Step 5: Commit** `git commit -m "M7 P1: overlay server and nuz ui"`.

### Task 7: Svelte overlay page

**Files:**
- Create: `ui/` (Vite + Svelte + TS: `package.json`, `vite.config.ts` with `base: "/"`, `index.html`, `src/main.ts`, `src/App.svelte`, `src/view.ts` (the view type above), `src/panels/*.svelte`, `src/sample-view.json`)
- Modify: `.gitignore` (`ui/node_modules/`, `ui/dist/`)
- Test: `ui/src/view.test.ts` (vitest) for the two pure helpers below

**Interfaces:**
- Consumes: the view JSON over `ws://<host>/ws`.
- Produces: `npm --prefix ui run build` → `ui/dist/index.html` + `ui/dist/assets/*`.

- [ ] **Step 1: Write the failing tests** — `hpColor(hp, max)` → "good" above 50%, "warn" above 20%, "bad" otherwise; `connectUrl(location)` → `ws://host/ws` (or `wss` on https).
- [ ] **Step 2: Run** `npm --prefix ui test` → FAIL.
- [ ] **Step 3: Implement** the page: body transparent, fixed 1920×1080; game hole 1440×960 at 0,0 left empty; team bar 1440×120 at 0,960 (six 240 px slots: icon, nickname, level, HP bar, status); right column x 1440 w 480: header 0-120, card 120-530, feed 530-1080 (newest bottom, slide-in, death red, badge gold); end card over the full 1920×1080 when `view.end` is set (episode and result, catches, deaths, team, goodbye, "See you next stream"). Pixel font (Silkscreen, bundled via `@fontsource/silkscreen`) for labels only; sprites `image-rendering: pixelated`. Reconnect every 2 s, keep the last view while down. `?sample` loads `src/sample-view.json` instead of the socket (for screenshots without a server).
- [ ] **Step 4: Run** `npm --prefix ui test && npm --prefix ui run build` → PASS, `ui/dist/index.html` exists.
- [ ] **Step 5: Commit** `git add ui .gitignore && git commit -m "M7 P1: Svelte overlay page"` (package-lock.json included, node_modules and dist not).

### Task 8: Goodbye habit and streaming notes

**Files:**
- Modify: `pipeline/guide.py` (`HABITS`), `docs/handover.md` (section 11 Commands: `nuz ui`), `README.md` if it lists commands
- Create: `docs/streaming.md`
- Test: `tests/test_guide.py`

**Interfaces:** none.

- [ ] **Step 1: Write the failing test** — `test_habits_ask_for_an_episode_goodbye`: some `HABITS` line contains "badge", "`narrate`" and "next stream".
- [ ] **Step 2: Run** `uv run pytest tests/test_guide.py -q` → FAIL.
- [ ] **Step 3: Add the habit** (one line, the guide's style): after winning a gym badge, or when the run ends, `narrate` a goodbye for the stream (this episode in a few lines, who carried it, who fell, what is next, see you next stream), then stop the stretch and report. Write `docs/streaming.md` from the spec's "Setup note" and "Episode end" sections (OBS scene, capture with scale filter Point, browser source URL, audio, Twitch output settings, start order, auto stop setup with `OBS_WS_PASSWORD`, ending, adding YouTube later).
- [ ] **Step 4: Run** `uv run pytest tests/test_guide.py -q` → PASS.
- [ ] **Step 5: Commit** `git commit -m "M7 P1: goodbye habit and streaming notes"`.

### Task 9: End-to-end check (overseer, after 1-8)

- [ ] Build the page, run `uv run nuz ui <rom> <a local won run> --replay --speed 200` and a lost run with deaths; take Playwright screenshots (1920×1080, scale 1) at the start, mid-battle, a feed with a death, and an end card; check every panel by eye against the spec. Real runs are local only: nothing from them is committed.
- [ ] Decision-log entry for any ruling made while building, then the PR (no merge).

## Order

Parallel wave 1: Tasks 1, 2, 3, 4, 5, 7, 8 (separate files; only Task 6 wires them together). Wave 2: Task 6. Then Task 9.
