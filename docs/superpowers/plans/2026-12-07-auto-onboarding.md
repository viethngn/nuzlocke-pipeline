# Automatic onboarding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `nuz onboard --auto <rom.gba>` takes a ROM on a supported engine from nothing to every `nuz doctor` tool ready, with an AI agent (any MCP-capable CLI, Sonnet by default) doing the judgement steps.

**Architecture:** A new package `pipeline/autoboard/` holds a resumable driver (phases: static, launch, intro, discover, story order, doctor loop, report) and an agent runner that shells out to a configured agent command with a per-call MCP config for the `nuz` server. Discovery's existing `ask` callback is routed to the agent. Test cheats the agent needs become MCP tools gated like `nuz dev`.

**Tech Stack:** Python 3 (uv), FastMCP (`pipeline/mcp_server.py`), mGBA bridge, pytest. Agent CLIs: Claude Code (`claude -p`), Codex (`codex exec`).

**Spec:** `docs/superpowers/specs/2026-12-07-auto-onboarding-design.md` (decisions D-380..D-383).

## Global Constraints
- Tools stay ROM independent with no play logic; judgement lives in the brief and the agent.
- Cheats and key presses only on an active run of story `pipeline-tests` (`pipeline.dev.require_test_run`); never on a real run.
- Never edit the tracked `.mcp.json`; per-call MCP configs are written under `roms/<id>/onboarding/` (git-ignored).
- The AI never writes profile values except `profile.area_order`; every other value comes from tables, extract, discover's checks or doctor.
- Unread is reported, never guessed (D-074).
- Default agent: Claude Code preset with `--model sonnet` (D-383).
- Decision numbers on this branch: D-384..D-399 (D-400+ belong to the expansion-1.15 branch).
- Every commit appends its decision entry and updates `docs/handover.md` when behaviour or commands change; commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Seaglass extraction stays byte-identical; `uv run pytest -q` passes after every task.

## Review Focus
1. **The agent hangs or crashes.** Expect a per-call timeout (default 30 min), the call counted as a failed attempt, a retry once, then the phase stops with the reason in the report. Never an endless wait.
2. **The agent answers with no `ANSWER:` line, or with an answer discover cannot use.** Expect one retry with a reminder of the format, then a failed attempt. Never feed free text to a step expecting a number.
3. **A real run is active when `--auto` starts** (`.nuz/session.json` names a run whose story is not `pipeline-tests`). Expect a refusal before any key press or cheat, telling the user to stop that run.
4. **The process dies mid-discover.** Expect the next `--auto` to resume at the failed phase. Discover keeps what earlier steps found (it saves on exception), and finished phases are not redone.
5. **The engine matches no layout file** (for example Heart & Soul before the 1.15.2 layout lands, or FireRed). Expect a stop in the static phase with "engine not supported: no layout matches" and the measured table sizes. Never a run of extract on wrong offsets.

---

### Task 1: Agent runner

**Files:**
- Create: `pipeline/autoboard/__init__.py`, `pipeline/autoboard/agent.py`
- Test: `tests/test_autoboard_agent.py`

**Interfaces:**
- Produces: `PRESETS: dict[str, list[str]]` (keys `claude`, `codex`). `claude` is `["claude", "-p", "--model", "sonnet", "--mcp-config", "{mcp_config}", "--strict-mcp-config", "--allowedTools", "mcp__nuz__*"]`, with the prompt on stdin. `codex` is `["codex", "exec", "-m", "{model}", ...]`, passing the nuz server via `-c mcp_servers.nuz.*`; the implementer checks the flags against `codex exec --help` when Codex is installed, otherwise follows Codex's published docs and marks it unverified in the report.
- Produces: `agent_command(rom_id: str, call_dir: Path, setting: str | None = None) -> list[str]`. `setting` is a preset name or a full template string. It is read from `NUZ_AGENT` env, else the repo-root `.nuz/agent.json` (git-ignored, `{"command": ...}`), else preset `claude`. Placeholders: `{mcp_config}`, `{rom_id}`, `{model}`.
- Produces: `write_mcp_config(rom_id: str, call_dir: Path) -> Path`, a copy of `.mcp.json`'s `nuz` server with `env.NUZ_ROM_ID = rom_id` and an absolute `--directory`.
- Produces: `ask_agent(rom_id: str, prompt: str, *, kind: str, timeout: float = 1800, setting: str | None = None) -> AgentReply`. It saves the transcript to `roms/<id>/onboarding/calls/<n>-<kind>.txt` and returns `AgentReply(answer: str | None, transcript: Path, ok: bool, why: str | None)`. `answer` is the text after the last line starting `ANSWER:`. It retries once with a format reminder when that line is missing.

- [ ] **Step 1: Write the failing tests.** Use a fake agent: a tiny Python script in `tmp_path`, set as a template via `setting="python {script} {mcp_config}"`, that echoes stdin and prints `ANSWER: 3`.
  - `test_answer_is_text_after_last_ANSWER_line`: assert `reply.answer == "3"` and `reply.transcript.exists()`.
  - `test_missing_answer_line_retries_once_then_fails`: the fake prints no ANSWER line. Assert the script ran twice (a counter file), `reply.ok is False` and `"no ANSWER line" in reply.why`.
  - `test_timeout_is_a_failed_reply`: the fake sleeps; `timeout=0.5`. Assert `ok is False` and `"timeout" in why`.
  - `test_mcp_config_sets_rom_id_and_leaves_tracked_file_alone`: `json.load(cfg)["mcpServers"]["nuz"]["env"]["NUZ_ROM_ID"] == "x-1"`, and `.mcp.json`'s bytes are unchanged.
  - `test_default_is_claude_sonnet`: `agent_command("x", d)[:4] == ["claude", "-p", "--model", "sonnet"]` with no env or config.
- [ ] **Step 2:** `uv run pytest tests/test_autoboard_agent.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement `agent.py`. Use `subprocess.run` with `input=prompt`, `capture_output`, `timeout`, and `cwd` set to the repo root.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run `uv run pytest -q`.
- [ ] **Step 5:** Add `roms/*/onboarding/` and `.nuz/agent.json` to `.gitignore`. Add a decision entry D-384 (agent runner, presets, answer format). Commit.

### Task 2: Test-run cheat tools over MCP, and tools on a bare profile

**Files:**
- Modify: `pipeline/mcp_server.py` (new tools), `pipeline/guide.py` (one help line per tool)
- Test: `tests/test_mcp_dev_tools.py`

**Interfaces:**
- Consumes: `pipeline.dev`: `require_test_run`, `log_cheat`, `give_item`, `set_money`, `heal_party`, `set_party_mon`, `add_party_mon`, `set_flag`, `set_var`, `set_badges`, `warp`. These are the same functions `cmd_dev` calls; read `cmd_dev` in `pipeline/cli.py` for their exact signatures and loaders.
- Produces: one MCP tool per cheat, named `dev_<name>`, whose docstrings start with `[dev]`. Each calls `require_test_run(rom_id)`, then the `pipeline.dev` function, then `log_cheat`. It returns `{"result": "done", ...out}`, or `{"result": "refused", "reason": str}` on `DevError`. Nothing is written when refused.

- [ ] **Step 1: Write the failing tests** (in the style of the fakes in `tests/test_dev.py`).
  - `test_dev_tool_refused_outside_a_test_run`: an active run with story `"tides"`. `dev_give_item("Potion")` returns `result == "refused"` and the fake client saw no write.
  - `test_dev_tool_logs_a_cheat_on_a_test_run`: in a `pipeline-tests` run, `events.jsonl` gets a `cheat` event with `what == "give-item"`.
  - `test_screenshot_and_press_buttons_work_on_a_skeleton_profile`: a profile with no symbols (as `onboard` writes it). `screenshot()` and `press_buttons([{"button": "A"}])` do not raise `ProfileError`. If they do today, make the smallest change so they need only the bridge.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the tools. They are thin wrappers that reuse `cmd_dev`'s loading code; move the shared part into a helper in `pipeline/dev.py` if `cmd_dev` and the tools would otherwise duplicate it.
- [ ] **Step 4:** Run the tests, then the full suite. Expected: PASS.
- [ ] **Step 5:** Add decision entry D-385. Commit.

### Task 3: Driver skeleton, static phase, layout pick and resume

**Files:**
- Create: `pipeline/autoboard/driver.py`, `pipeline/autoboard/state.py`
- Modify: `pipeline/cli.py` (`onboard` gets `--auto` and `--agent`; `--auto` calls `driver.run`)
- Test: `tests/test_autoboard_static.py`

**Interfaces:**
- Produces: `PHASES = ["static", "launch", "intro", "discover", "story_order", "doctor", "report"]`.
- Produces: `State` (JSON at `roms/<id>/onboarding/state.json`). It holds `{"done": [phase...], "attempts": {key: n}, "notes": [...], "agent": setting}`, with `load(rom_id)` and `save()`.
- Produces: `run(rom_path: Path, agent: str | None = None, until: str | None = None) -> int`. It returns 0 when every doctor tool is ready, 1 when stopped with a report, and 2 for refused (a real run is active). `until` stops after the named phase (for tests).
- Produces: `pick_layout(rom: RomImage) -> tuple[str, str] | None`. It returns `(layout key, layout file)`. For each file in `pipeline.rom.layout.LAYOUT_FILES`, it runs that layout's table finders read-only and checks the found species, moves and items strides against the file's `structs` sizes. It picks the layout where all three match. When none match, it returns None and the measured strides go to the report.
  - If the expansion-1.15 branch has landed, its layout file is just another entry. Do not hard-code versions.
- Static phase: `onboard(rom_path, layout=picked)`, then `cmd_tables`, then `run_extract(rom_id, None)`. A non-zero result is a stop with its output in the notes.

- [ ] **Step 1: Write the failing tests.** These need the local Emerald and FireRed ROMs, read from `~/Documents/Games/GBA`; `pytest.skip` when absent. Redirect `pipeline.paths.ROMS` to `tmp_path` for every test.
  - `test_emerald_picks_vanilla_and_extracts`: `run(emerald, until="static") == 0`; `profile.layout == "vanilla"`; `(tmp/rom_id/"extracted"/"trainers.json").exists()`.
  - `test_firered_stops_engine_not_supported`: `run(firered) == 1`. The report contains "engine not supported", and no `extracted/*.json` was written.
  - `test_finished_phase_is_not_redone`: run static twice, patching `run_extract` with a counter. Assert it was called once.
  - `test_real_run_active_refuses_before_anything`: `.nuz/session.json` points at a run with story `tides`. Assert `run(...) == 2` and no ROM folder was created.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `state.py`, `pick_layout` and the static phase. Each phase is a function `phase_<name>(ctx) -> bool`. The driver skips names already in `state.done` and stops on False.
- [ ] **Step 4:** Run the tests, then the full suite. Expected: PASS.
- [ ] **Step 5:** Add decision entry D-386 (layout pick by stride, resume state). Commit.

### Task 4: Launch, intro and discover with the agent answering

**Files:**
- Create: `pipeline/autoboard/brief.md` (tracked), `pipeline/autoboard/live.py`
- Modify: `pipeline/autoboard/driver.py`
- Test: `tests/test_autoboard_live.py`

**Interfaces:**
- Consumes: `ask_agent` (Task 1); `pipeline.rom.onboard.new_run(rom_id, run_id, story="pipeline-tests")`; `pipeline.launch.launch.start(rom_id, run_id, recover=False)`; `pipeline.rom.discover.discover(rom_id, ask=..., only=...)`.
- Produces: `phase_launch(ctx)`. It creates run `autoboard-1` (story `pipeline-tests`) unless it exists, then starts mGBA through the launcher and waits for the bridge.
- Produces: `phase_intro(ctx)`. It asks the agent (kind `intro`) to play from the title screen to the overworld with at least one Pokémon in the party and at least one Poké Ball in the bag. Before RAM can be read, the agent may use `screenshot` and `press_buttons` (the brief says so); a cheat may give the Poké Balls once the party is readable. The agent's ANSWER must be `ready` or `stuck: <why>`.
- Produces: `agent_ask(ctx, step: str) -> Callable[[str], str]`. Each discover question becomes a prompt: the brief, the question verbatim, and the step name. The return value is the reply's answer; `"enter"` maps to `""`. A failed reply raises `AgentFailed`, which the driver counts as a failed attempt for that step.
- Produces: `flag_signature(rom_id) -> dict | None`. It writes `roms/<id>/flag_signature.json` before discover when it is absent:
  - set: the flag that the profile's `mechanics.flag_bases` and system-flag base name as "Pokémon received" (the `FLAG_SYS_POKEMON_GET` analogue);
  - clear: all badge flags.
  If those ids are not known, it returns None and the `flags` step is left to the doctor loop.
- Discover phase: a full `discover(rom_id, ask=agent_ask(...))`. If it raises, the attempt is counted and the phase is retried once from the profile it saved.

- [ ] **Step 1: Write the failing tests** with a fake `EmuClient` and a fake agent, both from existing test helpers (`tests/test_discover_*` fakes).
  - `test_discover_question_reaches_the_agent_and_answer_returns`: a discover step asks "How many POKé BALLs do you have? (type the number)". The fake agent answers `ANSWER: 5`, and the step receives `"5"`.
  - `test_enter_answer_is_empty_string`.
  - `test_failed_agent_reply_counts_an_attempt_and_stops_after_two`.
  - `test_flag_signature_from_profile_bases`, using vanilla Emerald's mechanics: set includes `0x860` and clear includes `0x867..0x86E` (pret flags.h; cf. the hand-written `roms/emerald-us-f3ae0881/flag_signature.json`).
  - `test_launch_refuses_on_real_run` (reuses Task 3's guard).
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Write `brief.md`: what the agent is, the tools it may use, the test-run rules, the ANSWER format, never `press_buttons` to work around a refusal, and New Game settings (take each hack's defaults or "recommended" and report the choices). Then implement `live.py`.
- [ ] **Step 4:** Run the tests, then the full suite. Expected: PASS.
- [ ] **Step 5:** Add decision entry D-387. Commit.

### Task 5: Story order by the agent

**Files:**
- Modify: `pipeline/autoboard/driver.py`; the story-order code goes in `pipeline/autoboard/live.py` or a new `story_order.py`
- Test: `tests/test_autoboard_story.py`

**Interfaces:**
- Consumes: `extracted/areas.json`; `profile.area_order`, which has the shape `{order: [...], confirmed: bool}` as read and written by `pipeline/rom/extract/story.py:517-546` (read that code first; reuse its key names exactly).
- Produces: `phase_story_order(ctx)`. It asks the agent (kind `story_order`), giving it the area names from `areas.json` and the paths of `roms/<id>/docs/`. The ANSWER must be a JSON list of area names, and the evidence must go into the transcript. The driver checks that every name exists and none repeats, then writes `area_order = {"order": list, "confirmed": True, "by": "agent", "evidence": transcript path}` and re-runs `run_extract(rom_id, None)`.
  - A list that fails the check gets one retry that names the bad entries, then the phase is skipped with a note. It is not a stop, because the ROM can still be played on map order.

- [ ] **Step 1: Write the failing tests.**
  - `test_valid_order_is_written_confirmed_and_extract_reruns`.
  - `test_unknown_area_name_retries_then_skips_without_writing`.
  - `test_order_missing_areas_appends_them_in_map_order`. Areas the agent left out keep their extracted order after the listed ones, and this is noted in the report.
- [ ] **Steps 2-4:** Fail, implement, pass, then run the full suite.
- [ ] **Step 5:** Add decision entry D-388. Commit.

### Task 6: Doctor loop and report

**Files:**
- Create: `pipeline/autoboard/report.py`
- Modify: `pipeline/autoboard/driver.py`
- Test: `tests/test_autoboard_doctor.py`

**Interfaces:**
- Consumes: `pipeline.rom.doctor.diagnose(rom_id) -> {"tools": [...], "unverified": [...], "steps_to_run": [{"command", "when"}]}`.
- Produces: `phase_doctor(ctx)`. Loop:
  - Run `diagnose`.
  - If every tool's `status == "ready"`, return True.
  - Otherwise, for each `steps_to_run` entry whose step has fewer than 2 attempts, run `discover(rom_id, ask=agent_ask(ctx, step), only={step})`. The `when` text goes into the agent's prompt as the state to reach. Count one attempt each time.
  - Stop when no step has attempts left.
  - Also run the `extract`/`tables` fixes the doctor rows name, once each.
- Produces: `write_report(ctx) -> Path`, written to `roms/<id>/onboarding_report.md` (tracked). It lists:
  - each phase's result;
  - the doctor summary line and every tool not ready, with its reason;
  - every `unverified` item;
  - every cheat used (from the run's `events.jsonl`);
  - every agent call: kind, answer and transcript path;
  - the story order and its evidence;
  - the agent setting and model.

- [ ] **Step 1: Write the failing tests** with a patched `diagnose` and `discover`.
  - `test_loop_runs_named_steps_until_ready`.
  - `test_step_failing_twice_is_reported_and_loop_ends`.
  - `test_unverified_items_never_block`: `unverified` is non-empty and every tool is ready. Expect exit 0.
  - `test_report_lists_cheats_and_agent_calls`.
- [ ] **Steps 2-4:** Fail, implement, pass, then run the full suite.
- [ ] **Step 5:** Add decision entry D-389. Commit.

### Task 7: Docs, CLI help and handover

**Files:**
- Modify: `README.md` ("Adding a ROM": the `--auto` path first, the manual path after), `docs/handover.md` (sections 1, 11, 12 and the code map), `pipeline/cli.py` (help text)

- [ ] **Step 1:** Write the docs.
  - The agent setting: `NUZ_AGENT` or `.nuz/agent.json`, the presets, and how to change the model.
  - The phases.
  - Where the report and transcripts are kept.
  - What still needs a person: reviewing `area_order` and `profile.verified`.
- [ ] **Step 2:** Run `uv run nuz onboard --help` and check that `--auto` and `--agent` are shown.
- [ ] **Step 3:** Add decision entry D-390 if any rule was settled while writing. Commit.

### Task 8: Live end-to-end on vanilla Emerald (overseer runs it; the agent plays on Sonnet)

- [ ] **Step 1:** Copy the Emerald ROM to a scratch file with one padding byte changed past the ROM's used area. The SHA-1 differs, so it gets a new rom id and no pret symbols apply, which exercises AI-answered discovery like a hack. If any table check fails because of the byte, use the unmodified ROM under `--rom-id emerald-auto-1` instead and note in the report that pret symbols applied.
- [ ] **Step 2:** Run `uv run nuz onboard --auto <copy>` in the background. Expected: exit 0, every doctor tool ready, and `onboarding_report.md` written. Don't send any input to the run.
- [ ] **Step 3:** Read the report and spot-check three values against the existing `roms/emerald-us-f3ae0881/profile.json` (for example `gPlayerParty`, `sb1.flags` and one mode signature). They must be equal.
- [ ] **Step 4:** Stop the run at the discover phase, start it again, and check it resumes (Done #4).
- [ ] **Step 5:** Log findings as D-39x entries. Commit the report (not the ROM).

### Task 9: Heart & Soul and a second agent (after the expansion-1.15 branch merges into this one)

- [ ] **Step 1:** Merge `refs/heads/<expansion-1-15 branch>` here only after the user says so. Then run `uv run pytest -q`.
- [ ] **Step 2:** Run `uv run nuz onboard --auto "~/Documents/Games/GBA/Pokémon Heart and Soul (v2.0.6).gba"`. Expected: exit 0 and every doctor tool ready. The story order is confirmed from `roms/pokemon-hns-79ee6df0/docs/`.
- [ ] **Step 3:** For Done #2 (the user's choice, 2026-12-07: no Codex), run the intro and one discover step with `--agent` set to a full command template that uses a different Claude model (`claude -p --model opus ...`), proving the template path, not the preset.
- [ ] **Step 4:** Check Done #3: `test_firered_stops_engine_not_supported` passes against the real FireRed ROM.
- [ ] **Step 5:** Log decisions, update the handover, commit, and raise the PR against `main`. Don't merge it.
