# M5a: run log — design

Status: approved by the user 2026-11-17 (design shown in chat; screenshots local, D-102). Parent: spec §5.8, §5.10,
§5.12, §6; D-072 (UI contracts), D-101 (M5 split).

## Intent
Every later part of M5 writes into one record of the run: the comic writer reads the event log, the UI tails it and
`state.json`, and recovery needs save states. Nothing the agent does in play may go unlogged.

## Design
- **Run context.** The MCP server reads `{rom_id, run_id}` from `.nuz/session.json` (written by `./start.sh`). Play
  tools (everything except `get_state`) refuse with `failed/no_run` when no run is active.
- **`run.json`** `{story, attempt, status: active|lost|won|abandoned, started, ended, rules_hash, nickname_theme}`;
  `roms/<id>/stories.yaml` lists stories `{id, title, rules_template?, nickname_theme?}`. `nuz new-run <rom> <run>
  [--story <id>]` (default story = the run id) sets `attempt` = previous attempts in that story + 1, writes run.json
  and copies rules.yaml; `rules_hash` = sha256 of rules.yaml; `nickname_theme` from rules.yaml `nicknames.theme`.
  run-001 gets a run.json by a one-off `nuz new-run --adopt` (existing folder) — story "run-001", attempt 1.
- **Event log** `runs/<run>/events.jsonl`, append-only; the MCP process is the only writer (file lock). Event:
  `{id: "e000001", t (UTC ISO), frame, segment (badges owned), chapter: null, type, map: [g, n], map_name, xy, data,
  source: tracker|claude|user|rules, shot?, save?, note?, stream_safe: bool}`. Ids monotonic across restarts (read the
  last line). `stream_safe` defaults true; false for `decision` data marked private and for anything carrying wiki
  spoilers (5b decides those).
- **Automatic events** (source tracker), derived from each tool call's before/after state and its result:
  `goal_start`/`goal_end` (tool, args, status, reason, steps), `map_enter` (on map change, with `first_visit`),
  `dialogue` (lines seen), battle: `battle_start` (wild/trainer, opponent, party preview), `turn` (action, the
  preview it was decided on, resulting text), `battle_end` (outcome), `level_up`, `move_learned`, `evolution`
  (from battle results' new_events), `party_change` (party diff: added/removed/reordered), `manual_input` (raw
  `press_buttons`). Encounter verdicts, catches and deaths are 5b's, through the same writer.
- **Agent voice.** `battle_turn`, `catch`, `learn_move`, `answer_prompt`, `choose` and `walk_to`/`interact` take an
  optional `reason`; when given, a `decision` event `{kind, context, options[{label, numbers}], chosen, reason}` is
  written (battle turns embed the preview). New tool `narrate(text, mood?)` → `narration` event.
- **`state.json`** rewritten atomically after every tool call: party (species, nickname, level, HP, status, moves+PP),
  map + map name + area id, mode, badges, money, current goal, level cap (from bosses.json by badges), last event id.
- **Save states** in `runs/<run>/saves/` (git-ignored): rolling buffer of the last 5 at goal start
  (`goal-<event id>.ss0`), one before every trainer battle's first turn, one per milestone (badge, catch, death,
  evolution — hooks for 5b events). The event that triggered it carries `save`.
- **Recovery** is operator-only: `nuz recover <rom> <run> [--state <file>] --reason "<text>"` loads the state (latest
  by default) through the bridge and writes a `recovery` event. `./start.sh <rom> <run> --recover --reason …` calls it
  after the bridge is up. No MCP tool can load a state.
- **Screenshots** on `battle_start`, `battle_end`, `map_enter` with `first_visit`, and 5b's catch/evolution/badge/death
  events: `runs/<run>/shots/<event id>.png`, linked by `shot`. Local only (`runs/*/shots/` stays git-ignored, D-102);
  a later export bundles them with chapters.

## Non-goals
Rules and verdicts (5b), chapters and cast (5d), field drivers (5c), the UI (M7).

## Checks
Unit tests for the writer, ids across restarts, state.json shape, run.json/attempts, the recovery CLI refusing without a
reason. Live: a short session (walk, a wild battle with reasons, `narrate`) produces the expected events, state.json,
shots and save states; `nuz recover` restores the last goal-start state and logs `recovery`.
