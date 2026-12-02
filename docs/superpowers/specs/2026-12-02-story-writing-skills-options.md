# Story-writing skills: two options to decide between

Status: options for the user's decision, 2026-12-02. Nothing is built yet.
The user chose Option B. The design (`2026-12-02-story-writing-skills-design.md`) later changed the scope: the
skills are a general Nuzlocke storyteller, so they may know the genre, and every story needs a brief and a run log.

## What the user asked for
- Skills about **story writing only**. No Pokémon, Nuzlocke or ROM terms inside a skill.
- The skills take **inputs**: a run's logs and our docs (bible, cast, decisions). Whatever is project-specific lives in
  those inputs, never in the skills.
- The same skills work for **any ROM and any run**, with no change to a skill.

## What the skills have to handle (from the content session, 2026-12-02)
- **The record is the truth.** Outcomes and numbers are real and cited by event id. Dialogue, feelings and jokes are
  invented. Neither option's prose-writing tools assume this.
- **The record is big and noisy.** A full run has about 10k events:
  - Mostly noise: 3,830 `goal_start`/`goal_end`, 1,027 `decision`, 204 `map_enter`, 159 `flag_set`.
  - Story-bearing (a few hundred): `death` 9, `catch` 23, `badge` 5, `evolution` 11, `ko` 363, `turn` 1,385,
    `battle_item` 19, `narration` 190, `run_end` 1.
  - Today beats are found by hand with jq.
- **Format:** comics (4-panel pages and episodes) as well as prose.
- **Pain points:** (1) too much log, (2) continuity drift between the script, the image prompts, the bible and the
  log (a form shown after it evolved, a stale "live" status), (3) keeping the art on model.
- **Run-level inputs already exist, in the same shape for every ROM:**
  - `runs/<run>/events.jsonl`: ids `eNNNNNN`, plus `segment`, `type` and `data`.
  - `cast.json`: species history with event ids, status, level, moves.
  - `run.json`, `rules.yaml`.

## The shared piece (both options need it): a project "sources" file
One file per story project, for example `docs/content/sources.md`. It is the only place that knows about Nuzlocke:
- **Record files:** a glob such as `roms/*/runs/<run>/events.jsonl`, the id field (`id`) and the span field
  (`segment`).
- **What each kind of entry means for a story:**
  - *outcome*: true, must be cited (`catch`, `death`, `badge`, `evolution`, `run_end`).
  - *drama*: true, chosen from (`turn`, `ko`, `battle_item`).
  - *mood*: rewrite freely (`narration`).
  - *noise*: skip (`goal_*`, `decision`, `map_enter`, ...).
- **Character state:** `cast.json`, keyed by nickname.
- **Earlier attempts** of the same story: `stories.yaml` and `run.json`.
- **Where the bible lives, the format** (4-panel pages), **the narrator and tone.**

A new ROM or run changes only the paths. A different kind of project (a D&D campaign log, say) writes a different
sources file.

---

## Option A: install haowjy/creative-writing-skills, add a small record add-on

### What we'd get from upstream (v0.10.0, Apache-2.0, pinned)
- **14 skills:**
  - Craft: `story-review`, `reader-sim`, `character-sim`, `story-planning`, `creative-writing-craft`,
    `writing-principles`.
  - Memory: `story-memory` (a `kb/` with characters, timeline, canon, styles, issues).
  - Setup: `project-setup`.
  - Other: muse, workflow and staffing.
- **About 17 agents:** muse (the lead), writer, critic, continuity-checker, reader-sim, character-sim, outliner and
  others.
- **No hooks.** Its git hooks are only for contributors.

### Steps
1. Install it at project scope:
   - `/plugin marketplace add haowjy/creative-writing-skills`
   - `/plugin install creative-writing-skills@creative-writing-skills`
   - Pin it in `.claude/settings.json` so every worktree and session gets it.
2. Review the agents' frontmatter before first use:
   - muse, writer and critic declare `sandbox: danger-full-access` and `approval: never`. These are fields for other
     harnesses; check what Claude Code does with them.
   - Several agents list non-Claude models with fallbacks.
3. Run `/creative-writing-skills:project-setup` once, pointed at `docs/content/`:
   - The author's space is `docs/content/<run>/`.
   - `kb/` goes under `docs/content/kb/`, and `work/` under `docs/content/work/`.
   - It writes a root `AGENTS.md`. **Conflict:** the main checkout already has an untracked root `AGENTS.md` of
     unknown origin. Settle that first, or keep the plugin's `AGENTS.md` under `docs/content/`.
4. Override two upstream assumptions in that `AGENTS.md` (the kb layout doc allows it):
   - **Canon source.** Upstream canon comes only from the author or finished prose. Add: "outcomes in the record
     named by `sources.md` are canon; cite them by id."
   - **Format.** Upstream is prose-only (novels, serials). Add a 4-panel script format and point the writer at it.
     Its craft modes (draft, revision, line polish) still apply, but the genre guides and prose technique mostly
     don't.
5. Write our own add-on (generic, about 3 skills), in `.claude/skills/` or a small local plugin:
   - `record-beats`: reads `sources.md`, filters the record (jq) to outcome, drama and mood entries for a span, and
     writes a beat sheet of turning points, losses and close calls, each citing its id. Fixes pain point 1.
   - `record-continuity`: for every id a draft cites, rebuilds the state at that id (who is alive, their form, level,
     the score so far) and flags contradictions in the script, image prompts and bible. Upstream's
     continuity-checker only compares a draft with the `kb/`, so this covers what it can't. Fixes pain point 2.
   - `panel-script`: the 4-panel page and episode format, which upstream lacks.
6. Seed `kb/characters/` and `kb/timeline/` from the record and the existing bible, through `record-beats`.
7. Test it (see "How to test either option").

### Size
- Install and setup: half a day, mostly reviewing agent permissions and settling `AGENTS.md`.
- The add-on: about 3 skills plus the sources file, roughly 1–2 days with tests.

### Pros
- Mature craft depth for free: review levels, reader and character sims, failure-mode lists, outlining.
- Upstream maintains and improves the craft. We maintain only about 3 skills.
- Agents for parallel critique lanes and a 2-round critique cap come built in.

### Cons
- **Two conventions in one project.** Upstream's `kb/` and `work/` plus our sources file and beats. Two continuity
  checkers (theirs against the kb, ours against the record) can disagree.
- **Prose-first.** Comics are bolted on, and most of `creative-writing-craft` doesn't apply.
- **Record-as-truth is an override,** not the design. Every upstream update can drift back to "the author is the only
  source".
- **A big surface:** 14 skills and 17 agents in every session's list, more chances of a wrong skill firing, more
  context used.
- Agent permission fields and a new root `AGENTS.md` to vet and keep in check.
- The best experience assumes Meridian (`meridian-cli`) for cross-provider lanes, which we won't use.

---

## Option B: our own small generic skill set (borrowing upstream's patterns)

The licence (Apache-2.0) lets us reuse their ideas and text with attribution. Things worth keeping:
- Canon only from confirmed sources.
- Diagnosis apart from rewriting.
- Reader-sim personas.
- A 2-round critique cap.
- A list of LLM writing failure modes.

### Skills (6, story-writing only, in `.claude/skills/story-*`)
1. `story-setup`: a one-time interview that writes the project's `sources.md` (the shared piece above). It asks for:
   the record files, the entry kinds, the id field, the cast file, the bible's location, the format (panel script or
   prose), the narrator, the tone, and a "never" list.
2. `story-beats`: turns a record span into a beat sheet: candidate turning points, losses, close calls, first and last
   appearances, and the "previously on" from earlier attempts. Each beat cites its id. Picking which beats make the
   episode stays with the writer.
3. `story-bible`: keeps the bible in two layers:
   - **Record canon:** status over time, deaths with their cause, the score. Rebuilt from the record, never edited
     by hand.
   - **Invented canon:** personalities, backstory, running jokes, voice notes. Written only after the author
     confirms.
   
   It also keeps open threads and callbacks.
4. `story-draft`: writes an episode in the configured format from a beat sheet, the bible and a stated emotional
   target per page. Every factual line cites an id; invented lines carry no citation. Comics come first; prose is a
   second format block.
5. `story-continuity`: checks a draft and its sibling files (image prompts, bible) against the record's state at each
   cited id and against invented canon. Reports contradictions with their evidence and severity. Fixes pain point 2.
6. `story-review`: three lanes:
   - an editor (structure and pacing per page and episode)
   - a first-time reader
   - a character-voice check
   
   It reports findings only; rewriting is `story-draft`'s job. It stops after two rounds, and what's still open goes
   to the author.

Not in scope: research, style creation and art model sheets (pain point 3). Art belongs with the image prompts; it
could become a seventh skill later.

### Steps
1. Write a sources file for one story by hand first: it tests the format before `story-setup` exists.
2. Build `story-beats` and `story-continuity` first, since they fix the two costly pain points. Test them on
   a real run.
3. Build `story-bible`, seeding it from a story's bible and the runs' `cast.json`.
4. Build `story-draft` and `story-review`.
5. Build `story-setup` last, once the sources file has settled.
6. Skill evals with `skill-creator`: trigger tests (the right skill fires) and output checks on fixed inputs.

### Size
- About 6 skills plus evals, roughly 3–5 days.
- The craft content is thinner than upstream at first, and we improve it ourselves.

### Pros
- **One convention,** built around "the record is true, the rest is invented". No overrides to keep alive.
- **Comic format is first-class.** Prose is an option, not the default.
- **Small surface:** 6 skills, no agents and no external plugin to vet or pin.
- Each skill is short enough to read in a minute, and it says nothing about a game.
- Works beyond this project: any structured log with ids (other ROMs, other games, a tabletop campaign).

### Cons
- More to write and maintain: about twice Option A's build effort.
- Less craft depth on day one: no genre guides, fewer review levels, no prose technique library.
- No ready-made parallel agent lanes. Review runs inline or through general subagents.
- Improvements from upstream don't reach us unless we port them by hand.

---

## How to test either option
- **Replay:** run beats, draft and review on a span that already has a hand-made episode, and compare: every death, catch and badge in the span appears and cites the right id, and nothing
  contradicts `cast.json`.
- **Fresh span:** a span with deaths that no hand draft covers yet. The quiet-death tone rule
  gets tested there.
- **Seeded error:** draw a Pokémon in its pre-evolution form after its `evolution` id. The continuity check must
  flag it.
- **Generic check:** run the same skills on another run (no hand edits) with only `sources.md` paths
  changed. A grep for story and ROM names under `.claude/skills/story-*` must find nothing.

## Recommendation
**Option B.** The two pain points that cost time, too much log and continuity against the record, need new skills
under either option. Upstream's value is craft depth, but it's prose-first and author-as-truth, so under Option A
most of its 14 skills would be loaded and overridden more than used. A small set designed around a factual record
fits better, stays generic, and can still borrow upstream's best rules.

Pick **Option A** if craft depth matters more now than one clean convention, for example if you plan to write prose
chapters too.
