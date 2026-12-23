# M7 P1: Twitch stream overlay (design)

Date: 2026-12-15. Milestone M7, step P1 (spec §5.12, D-071, D-072). Branch `claude/stream-setup`.

## Intent
Stream Nuzlocke runs on Twitch with the agent's thinking on screen: what it decided, why, and the numbers it decided on.
The overlay is the stream's face (there is no webcam), so the reasoning feed and the decision card carry the stream.
YouTube comes later as a second OBS output (a multistream plugin or Restream); the overlay does not change for it.

## Goals
- A transparent 1920×1080 page that OBS loads as a browser source over a window capture of mGBA.
- It works live, during a real run, and as a replay of a finished run, for testing and for rehearsing a stream.
- An OBS refresh or a server restart loses nothing: the page reconnects and catches up.
- A short setup note for OBS and Twitch.

- **One stream = one badge segment** (user, 2026-12-15): a stream covers play up to and including a gym win. The
  badge ends the episode with a proper goodbye; the Elite Four and Champion segment is the last episode; a run lost
  mid-segment ends its episode at `run_end`. the last won Seaglass run's segments took 0.9-4.0 h of play each (9 episodes), so every
  stream stays well under YouTube's 12 h archive limit for later.

## Non-goals (this step)
- The tracker scene, the memorial card, OBS scene switching (P2). The management app (P3). Video inside the page.
- OBS control beyond stopping the stream (scene switching is P2).
- Talking to Twitch: no chat bot, no title updates, no clips, no Twitch API or keys (user's choice, 2026-12-15).
- YouTube.

## Anti-goals
- The overlay or its server never presses a button, never talks to the bridge or the MCP server, never writes run files.
- No spoilers: boss teams and encounter tables never show (D-071).
- Nothing with `stream_safe: false` reaches the page.
- A busy feed nobody can read: raw button presses and walking steps never show.

## Constraints
- Files are the bus (D-071): the pipeline already writes `roms/<rom>/runs/<run>/events.jsonl` (append-only, monotonic
  ids `eNNNNNN`), `state.json` (atomic rewrite after each tool call), `run.json`. The MCP server is untouched.
- Stack decided in D-071: FastAPI server in the same uv project (new deps: `fastapi`, `uvicorn`, `obsws-python`), Svelte + Vite +
  TypeScript client. Node 26 is installed.
- Sprites come from the ROM: `roms/<rom>/extracted/sprites/` (`icons/<species-slug>/icon-0.png`, `sprites.json`).
- GBA video is 240×160; at 6× it is 1440×960, top-left. Overlay layout (D-071, "chosen"):
  ```
  +----------------------------------------+-----------------+
  |                                        | Run header      |  480×120
  |   mGBA window capture 1440×960         +-----------------+
  |   (the page leaves this transparent)   | Decision card   |  480×~410
  |                                        +-----------------+
  |                                        | Reasoning feed  |  480×~550
  +----------------------------------------+                 |
  | Team bar 1440×120: six 240 px slots    |                 |
  +----------------------------------------+-----------------+
  ```

## Approaches considered
1. **FastAPI + Svelte, server builds the view (chosen).** The server reads the run files, turns them into a small
   view model (header, team, card, feed items) and pushes it over one WebSocket. The page only draws. Stack as decided
   in D-071; all event knowledge stays in Python, testable with pytest against real run logs.
2. Server forwards raw events; Svelte page interprets them. Less Python, but the event logic would live in
   TypeScript with no tests in this repo's test setup, and live and replay would each need it.
3. Plain HTML/JS page with no build step. Cheaper, but D-071 chose Svelte; not reopened.

## Design

### Command
`uv run nuz ui <rom-id> <run-id> [--port 8765] [--auto-stop] [--replay [--speed 10]]`
- Serves `http://localhost:<port>/overlay` (the page) and `ws://localhost:<port>/ws`.
- Live (default): follows the run's files as they grow.
- `--auto-stop`: stops the OBS stream after an episode's end card (see Episode end). Ignored with `--replay`.
- `--replay`: plays the run's `events.jsonl` from the start, at `speed`× real time, with any gap longer than 5 s
  (after speed) shortened to 5 s. When it reaches the end it holds the last view.
- Serves the built client from `ui/dist/`. If missing, it exits with the build command to run.
- Separate from `./start.sh`; nothing in the play path changes.

### Server (Python, `pipeline/ui/`)
- **View builder:** a pure function-style reducer: `view = apply(view, event)` for each event, plus
  `view = with_state(view, state_json)` in live mode. Unit-tested on committed fixtures shaped like real logs.
- **Run header:** story and attempt (`run.json`), deaths (count of `death` events), caught (`catch` events),
  badges (`badge` events, or `state.json` `badges` live), level cap (`badge.data.new_cap`, or `state.json`
  `level_cap` / `level_cap_lifted` live), current goal (latest goal of a "worth showing" tool: `travel_to`,
  `walk_to`, `find_encounter`, `heal_at_center`, `buy`, `grind`, `catch`, with its target), area name.
- **Team bar:** live: `state.json` `party` (nickname, species name, level, hp/max_hp, status). Replay: `state.json` is
  only the final state, so the team comes from the latest party snapshot in the log: `party_change.data.party`
  (membership, order, level), `battle_start` and `decision.data.context.state.party` (hp "a/b", lv, status). HP in
  replay is as fresh as the last such event (good enough for testing; live is exact).
  `battle_start.data.party` has hp/max_hp but no nickname: match it to the nickname by `personality` (from
  `party_change`). Icon: `extracted/sprites/sprites.json` `pokemon[<species id>].icon[0]`
  (`icons/<slug>/icon-0.png`), served under `/sprites/`.
- **Decision card:** in battle (between `battle_start` and `battle_end`): our mon vs the foe now out, then the latest
  `turn` event's preview rows (`data.preview.mine`: move, minPct–maxPct, ko text) with the chosen move marked
  (`turn.data.action.move` is an index into `preview.mine`; other actions (switch, item, ball, run) show as one line).
  The reason is the `battle_turn` decision's `reason`, logged just before its `turn` (`turn.data.reason` is a machine
  code, never shown). **Spoiler rule:** a trainer `battle_start.data.opponent` lists the boss's whole team; the card
  shows only the foe currently out (from the turn's hits / the decision's `context.state.enemy`), never that list. Out of battle: area card: area name, this area's encounter (latest `encounter` +
  `encounter_end` / `catch` for that `area_id`: species, outcome, nickname) or "none yet".
- **Reasoning feed (newest at the bottom, last ~30 items):** `narration` (text, mood), `decision` with a `reason`
  (kind + reason), and one-line items for `catch`, `evolution`, `badge`, `death` (count `death` only, never `faint` or
  `whiteout`), `run_end`. Nothing else. Decisions of kind `battle_turn` go on the card, not the feed, and the busy
  kinds `step`, `interact`, `party_order`, `press_buttons`, `advance_dialog`, `answer_prompt` are left out
  (a full won run has ~1,450 reasoned decisions; my call, to keep the feed readable).
- **Filter:** any event with `stream_safe: false` is dropped before the reducer. Paths (`shot`, `save`) never reach
  the page.
- **Live follow:** poll `events.jsonl` (by byte offset) and `state.json` (by mtime) every 250 ms. A partial last line
  waits for the next poll.
- **WebSocket protocol:** on connect, the server sends `{"type": "view", "view": ..., "last_id": ...}`; on each
  change it sends the new view the same way (the view is small, so no diffs). A reconnect gets the current view, so
  nothing is lost.

### Client (Svelte, `ui/`)
- One page, `/overlay`, transparent background, fixed 1920×1080, four panels placed as in the layout above.
- Reconnects the WebSocket every 2 s while it is down; shows nothing broken while waiting (keeps the last view).
- Pixel font for labels only; sprites with `image-rendering: pixelated`; HP bar green / yellow / red at 50% / 20%.
- Feed items slide in; a death item is red, a badge gold.

### Episode end and goodbye
- **Trigger:** a `badge` event (episode won) or `run_end` (run won or lost). The episode number is the segment
  (badge count before the fight + 1; the league is episode 9 on an 8-badge game).
- **The agent says goodbye:** the standard play guide (`pipeline/guide.py`, the player briefing) gains one
  instruction: after a gym badge, or when the run ends, narrate a sign-off (`narrate`): what this episode was about,
  who carried it, who fell, what is next, "see you next stream", then stop for the episode and report. No tool change:
  ending a stretch is the overseer's and the player's flow already.
- **The overlay shows an end card** over the whole 1920×1080 (the game hidden behind it), fading in once the goodbye
  narration after the trigger arrives, or 60 s after the trigger if none comes. It shows: the episode number and its
  result (badge N won, run won, run lost), this episode's catches and deaths, the team with icons, the fallen of this
  episode, the goodbye text, and "See you next stream". It stays until the stream is stopped.
- **Stopping the stream:** with `--auto-stop` (user, 2026-12-15), the server tells OBS to stop streaming (obs-websocket
  v5, `obsws-python`, `StopStream`) 45 s after the end card shows. It connects to `localhost:4455` with the password
  from the environment variable `OBS_WS_PASSWORD` (set by the user; never stored or logged by the pipeline). It acts
  only on the two triggers, never in replay; if OBS cannot be reached it prints why and does nothing else. Without the
  flag the user stops the stream in OBS. Stopping is the only OBS call in P1.
- **Next stream:** `uv run nuz ui <rom> <run>` again. Live mode shows the end card only for a trigger that arrives
  while the server runs, so a fresh start never opens on last episode's card; any later event hides a shown card.
- Replay shows each episode's end card for 10 s and continues, so a whole run can be rehearsed.

### Setup note (`docs/streaming.md`)
OBS scene: window capture of mGBA (1440×960 at 0,0, scale filter Point), browser source
`http://localhost:8765/overlay` 1920×1080 on top, Application Audio Capture for mGBA. Output to Twitch: Apple VT
H.264, 1080p60, ~6000 kbps CBR, keyframe 2 s. Start order: `./start.sh`, then `uv run nuz ui <rom> <run>`, then OBS.
Ending: with `--auto-stop`, enable Tools → WebSocket Server Settings in OBS, set a password, export it as
`OBS_WS_PASSWORD` before `nuz ui`; the stream stops 45 s after the end card. Without it, wait for the card and the
goodbye, leave it up ~30 s, then Stop Streaming. Adding YouTube later: a multistream plugin or Restream, same scene; keep YouTube broadcasts under 12 hours.

## Testing
- Reducer tests on small hand-made fixtures (committed, no story names): header counts, team from snapshots, card in and out of battle, feed filter, `stream_safe` drop.
- Server test: WebSocket connect gets a view; an appended event produces a new view (temp run dir).
- Every real event is `stream_safe: true`, so the filter is tested with fixtures only.
- Auto stop: a fake OBS client records one StopStream 45 s (time injected) after a trigger; none in replay; none
  without the flag; an unreachable OBS logs and does not raise.
- End card: fixture tests for badge and run_end triggers, the 60 s fallback, the card hidden by the next event.
- Done when: `uv run nuz ui <rom> <a won run> --replay` drives the overlay in a browser (checked with
  Playwright screenshots) with no manual input, and a lost run with deaths shows them (real runs are local, git-ignored; checked by hand, not in tests).

## Left to the builder
Exact styling within the layout, feed item wording, the poll interval, how the species id maps to the icon slug.
