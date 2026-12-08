# Automatic onboarding: a new ROM to ready to play with no human (design)

Status: draft for approval, 2026-12-07. Decisions: D-500 (FireRed paused, this first), D-501 (approach A, test ROMs,
builder-check calls).

## Intent and why
Anyone using this pipeline should be able to give it a ROM and let it run until the ROM is ready to play, with no
person at the keyboard. Today onboarding works (slice 1 proved it on vanilla Emerald, D-377), but it needs someone to
play the intro, answer `nuz discover`'s questions ("start a wild battle, then press Enter"), write
`flag_signature.json`, confirm the story order and read `nuz doctor` to pick what to re-run. On Emerald, Claude did
those by hand with a playing agent and test cheats. This design turns that into one command.

The user does not need FireRed for a story now, so FireRed (M6 slice 2) is paused (D-500). This work makes every
later base cheaper: once a base's code exists, its ROMs onboard by themselves.

## Goals
- One command, `nuz onboard --auto <rom.gba>`, takes a ROM on a supported base from nothing to ready to play:
  the profile, `extracted/*.json`, a passing `nuz doctor` (every tool ready), a test run, and a report.
- No human input during the run. Every step that needs judgement goes to an AI agent.
- The AI is not tied to one provider: any agent CLI that can use an MCP server (Claude Code, Codex, Gemini CLI, ...)
  is plugged in by one setting.
- It can be stopped and resumed: a second run continues from what is already done.
- A ROM on an unsupported base (FireRed, CFRU) stops early with a clear report, not a broken half profile.

## Non-goals
- No new base support (FireRed, Ruby/Sapphire, CFRU stay later slices).
- No agent loop of our own and no model API calls from Python (approach B was not picked).
- No change to how a real run is played, and no change to the expansion or vanilla readers' behaviour.
- Not headless: mGBA still runs with its window (start.sh as today).

## Anti-goals
- The AI making up profile data. The AI only plays the game and answers questions about what is on screen; every
  value still comes from discover's own checks, extraction and doctor (D-074: unread is reported, never guessed).
- Cheats or key presses on a real run. Everything happens on a test run (story `pipeline-tests`), as today.
- The AI working around a rule refusal with raw `press_buttons`.

## Approaches (picked by the user: A)
- **A. Python driver, AI plugged in as a command** (picked). `nuz onboard --auto` owns the order, retries and the
  doctor loop. Only judgement steps go to the AI: playing the intro, getting the game into the state a discover step
  asks for, and the story order. The AI is a configured agent command that drives the game through the existing
  `nuz` MCP tools and `nuz dev` cheats.
- B. Our own agent loop calling any model API (LiteLLM). Rejected: we would build and keep an agent loop, add a
  dependency, and weak models play intros badly.
- C. One agent with one long brief does it all. Rejected: hard to repeat, hard to resume, depends on the agent
  following a long brief.

## The design
1. **Static part (no AI, no emulator):** identify the ROM; stop with a report if its base has no reader code yet;
   `onboard` (the profile skeleton), `nuz tables`, `nuz extract`. Pret symbols apply on known SHA-1s as today. The
   layout (vanilla or expansion) is picked from which layout's table finders succeed, not from a default; a table
   no finder locates is a reported failure (Heart & Soul's `species` is the known first case, see below).
2. **Start the game:** create a test run (story `pipeline-tests`) and launch mGBA through the existing launcher.
3. **Intro (AI):** the agent plays from the title screen to the overworld with a Pokémon and Poké Balls (the first
   point every discover step can be reached from; handover section 12, "Onboarding a vanilla ROM"). Before the profile
   can read RAM, the agent's only inputs are `screenshot` and raw `press_buttons`: no rule is in play yet, so this is
   not a work-around of a refusal; once symbols exist it uses the normal tools. Done is checked by the driver from RAM
   where the profile can already read it, otherwise from the agent's answer.
4. **Discover (AI answers the questions):** `discover()` already takes `ask` as a function. The driver passes an `ask`
   that sends the question to the agent ("get the game into this state, then answer"), waits for it, and returns the
   agent's answer. The agent may use test cheats (warp, add-party-mon, give-item, set-flag ...) to get there.
   Discover's own checks still decide what is found. The cheats the agent needs are offered as MCP tools that refuse
   outside a test run (the same gate as `nuz dev`), so the agent needs no shell access.
5. **Flag signature:** written before the `flags` step from data the ROM already gives: flags the intro's scripts set
   (extracted flag setters) plus flags known clear. The agent writes it only if that data is missing.
6. **Story order:** the agent reads `roms/<id>/docs/`, the walkthrough and the extracted areas, and writes a
   **confirmed** order to `profile.json -> area_order` (what `extract/story.py` reads) with its evidence; the driver
   then re-runs `nuz extract` so areas and segments use it. The report shows the order and the evidence so a person
   can check it later; it never blocks the run. (Claude's call, D-501; the user did not pick between confirm and
   propose.) This is the one place the AI writes profile data: it is an ordering of extracted areas, not a value.
7. **Doctor loop:** run `nuz doctor --json`; for each tool not ready, run the `discover --only <step>` it names (with
   the AI answering). Stop when every tool's `status` is ready, or when a step has failed twice; then write the
   report. "Ready" is the tool status only: `profile.verified` stays a later human review and the `unverified` items
   no step can fill (heap fields, unfound modes) are listed in the report, never waited on.
8. **Report:** `roms/<id>/onboarding_report.md`: what passed, what failed and why, every cheat used, every AI
   answer, the story-order evidence, and the agent and model used. Each AI call's transcript is kept in the run folder.

**The agent setting:** one command template, set in a git-ignored local config or an environment variable, with
presets for Claude Code and Codex. The Claude Code preset uses Sonnet (the user's call, D-503); the model is part
of the command, so a user can change it. The driver gives the agent a prompt (the onboarding brief plus the question) and the
`nuz` MCP server for this ROM (its `NUZ_ROM_ID`) without editing the tracked `.mcp.json`. The agent's last line is its
answer. The brief (how to use the tools, the test-run rules) lives in the repo as a tracked file, shared by every agent.

## Constraints
- Tools stay ROM independent with no play logic; the onboarding brief and the AI hold the judgement.
- Test cheats only on test runs; never on a real run (existing gates stay).
- Decision log and handover are updated in the same commit as each change.
- Seaglass and vanilla Emerald outputs stay unchanged; the existing suite is the guard.

## Left to the builder
- The config file name and the exact command template syntax; how each preset passes the MCP server to its CLI.
- How the driver waits for the agent (timeouts per step) and how transcripts are stored.
- Which existing launcher and test-run helpers it reuses (prefer reuse over new code).
- Task slicing and test fixtures (fake agent command for tests; one live end-to-end run at the end).

## Test ROMs (user's choice, D-501)
- **Vanilla Emerald** (known SHA-1, pret symbols): the easy path.
- **Pokémon Heart & Soul v2.0.6** (`~/Documents/Games/GBA/Pokémon Heart and Soul (v2.0.6).gba`, SHA-1 `79ee6df0…`,
  header BPEE "POKEMON HNS", 32 MB; rom id `pokemon-hns-79ee6df0`), the user's next play (D-502). It is built on
  **pokeemerald-expansion 1.15.2**, not the 1.9.3 the pipeline reads (Pokémon entry 268 bytes vs 208, move 68 vs 56,
  items not found), so it needs expansion 1.15 support before any onboarding. Its source is public at tag
  `Release-v2.0.6`. Its docs are in `roms/pokemon-hns-79ee6df0/docs/` and `hack_features.yaml` is filled from them.

## Done when
1. `nuz onboard --auto` on vanilla Emerald (a copy under a new rom id) and on Heart & Soul (once expansion 1.15 support exists) each end with every doctor
   tool ready and a report, with no human input, using Claude Code as the agent.
2. The agent setting works as a full command template, not only the preset: checked with a different Claude model on the intro and one discover step (the user chose this over installing Codex, 2026-12-07).
3. A FireRed ROM stops at step 1 with a clear "base not supported yet" report.
4. Stopping mid-run and running again continues, not restarts.
5. The existing suite passes (`uv run pytest -q`), and Seaglass extraction is byte-identical.
