# Nuzlocke story-writing skills: design

Status: v3 (after a builder check) for the user's approval, 2026-12-02. The user chose Option B in
`2026-12-02-story-writing-skills-options.md` (our own small set). v3 refocuses the skills as a general Nuzlocke
storyteller: every story needs two inputs, an author's brief and a run log.

## Intent
A Nuzlocke run is a true record of small, real losses. These skills turn one into fiction people want to read. What
happened in the run stays true; the teller, the dialogue and the feelings are invented.

The user's three hard requirements:
1. **A creative writer for Nuzlocke stories in general.** The skills know the genre: permanent deaths, one chance
   per area, nicknames, gyms, a wipe ending everything. They know nothing about any one story or run. The teller,
   cast, tone, format and reader all arrive in the brief.
2. **Two required inputs.** Every story starts from an author's **brief** and a **run log**. Without both, the
   skills ask for the missing one; they never improvise it.
3. **The essence of creative writing.** The output never reads as AI- or machine-made. This bar outranks everything
   else here.

### What "machine-like" means for a Nuzlocke story
- It walks the log in order, one beat per event, often starting with a roster table.
- It borrows the player's play-by-play voice ("ok, going for the catch") instead of a teller's.
- It puts numbers in every beat (levels, HP, turn counts) and nobody wants anything.
- Every death gets the same treatment: a dramatic last stand, a eulogy, a lesson.

What works instead:
- It starts from the teller's situation, not from event one.
- It shows feeling through behaviour.
- It builds scenes on the game's own moments: a line an NPC said, the first time in a new town.
- It uses numbers only where they hurt ("4 HP left").

The log decides what happens; it never decides how a page reads.

## Goals
1. A short, readable list of a run span's material in minutes, instead of hand-filtering thousands of events.
2. Every outcome on a page (who is alive, their form, the badges) matches the log at that moment.
3. Pages read as authored: a teller with wants, subtext, specific detail, restraint, varied rhythm, and the voice
   the brief asks for.
4. Works for any run on any ROM the pipeline plays, with no change to a skill.
5. The author owns meaning, taste and every revision. The skills offer, ask and report.

## Non-goals
- Art, image prompts and model sheets.
- Research, genre guides beyond Nuzlocke, unattended episode generation.
- Changes to `nuz` or the event log. A log bug is reported to whoever runs the play session.
- Stories with no run behind them. Pure fiction is out of scope for now.

## Anti-goals (a failure even if it works)
- Pages that follow the log's order, carry a citation on every beat, or a number in every beat.
- Every page built to the same template. Uniformity is a machine signal.
- Tidy endings, silver linings, everyone emotionally fluent, feelings named instead of shown, one voice for all.
- Invented facts presented as run facts, or a run fact bent to suit the story (a death softened into a faint).
- Anything about one particular story inside a skill.

## Approaches (decided)
- **A. Install haowjy/creative-writing-skills and add run-log skills.** Rejected: it is prose-first and treats the
  author as the only source of truth, and its large surface would mostly be overridden.
- **B. Our own small Nuzlocke set (chosen).** It borrows upstream's craft (Apache-2.0, credited in a `NOTICE`): the
  failure modes, the reader reward channels, the scene rules, reader-sim and character-sim, and quote-anchored
  critique.

## The design

### The two inputs
**The run log**, as the pipeline already writes it for every ROM:
- `roms/<rom-id>/runs/<run-id>/events.jsonl`: one entry per line with `id` (`eNNNNNN`), `type`, `segment` and
  `data`.
- Beside it: `cast.json` (each mon's history), `rules.yaml`, `run.json`.
- Species names: `roms/<rom-id>/extracted/species.json`.

The skills know this format directly; it is the pipeline's, not a story's. They read files only and never call
`nuz` tools.

**The brief**, written by the author, one per story: `brief.md` in the story's folder. Front matter for the fields
the skills read, then the author's own words:
```markdown
---
runs:                                  # required: one or more tries, oldest first
  - roms/<rom-id>/runs/<run-a>
  - roms/<rom-id>/runs/<run-b>
span: {from: run-b:e000000, until: run-b:e002000}  # optional: everything otherwise
teller: who tells it                   # required, may be "none" for third person
pov: first person                      # first person | close third | ...
format: panel-4                        # panel-4 | prose
conventions:                           # optional: how this story uses the format
  - captions are the teller's thoughts; everyone else speaks in bubbles
reader: has played the games, has never seen this run
taste:                                 # the author's own rules
  - deaths are quiet
voice_samples: []                      # optional: pages the author approved, for voice only
---
The premise in the author's words: who the teller is, what they want, what they hide,
why this run matters to them, the world around the game.
```
The example above is made up. The skills ship a blank template and one made-up filled example, never a real story.

A story folder holds `brief.md`, `invented.md` (canon the author confirmed: personalities, running jokes, voice
notes), `issues.md`, and the episodes. Story folders live in `docs/stories/<story-id>/` (they are authored text,
not game files, so they are tracked); the skills take the folder's path.

**Several tries in one story.** A story may span one try or several. Each try's log numbers its ids from
`e000000`, so once a brief lists more than one run, every citation carries its run: `run-b:e000812`. With a single
run, bare ids are fine. Earlier tries are memory: their deaths, the names they used and how they ended are
material the teller can carry, and continuity checks a page against the try it is set in.

If a skill needs a fact that is in neither the brief nor the log, it asks the author. It never assumes.

### The skills (5) and the shared craft file

**`story-craft.md`** (shared, read by every skill). How to write a Nuzlocke story, not any one story.
- **The log is a skeleton, not a script.** Most of it never reaches the page, and order follows the feeling. Pages
  with no citation are normal.
- **A teller with wants.** The teller wants something and hides something; narration is that view, not a report.
- **Nuzlocke as a source of story, with its traps:**
  - Deaths are permanent, so attachment is the engine: a nickname, a habit, a moment of trust before the loss.
    Trap: every death as a speech.
  - One chance per area makes every encounter a small gamble. Trap: narrating every throw.
  - The wipe hangs over everything. Trap: saying so on every page.
  - Earlier attempts, the graveyard and reused names are memory. Trap: a montage of the dead.
- **The ten failure modes, each with its fix** (from upstream): scope creep, a flattened or shared voice,
  info-dumps, named feelings, tension resolved early or a silver lining, commentary after the moment, settling what
  the author left open, over-intense language, drift from the voice samples.
- **Machine signals, used as a check and not a ban-list:** clean but hollow prose, tidy summary endings, negation
  pairs ("it wasn't X, it was Y"), stock physical tells, unearned positive emotion, every sentence on one template,
  page order equal to log order.
- **Review questions (asked by review, never a drafting template):**
  - Which reader reward does this page give: being carried along, pleasure in the words, minds shown through
    behaviour, pace, or curiosity?
  - What would the reader lose without this beat or line?
  - What stays unsaid?
- **Formats** are structure only. Panel-4 is four panels a page, each with one drawable action; prose is scenes and
  paragraphs. Who speaks where comes from the brief's `conventions`. Citations sit at the end of a line, outside
  any text the reader sees.

**`story-beats`**: material, not a plan.
- `scripts/record.py` reads one or more run folders. Ids it takes and prints are qualified (`<run-id>:eNNNNNN`)
  when there is more than one run. **Flags:**
  - `--from/--until <id>`, `--kinds`, `--about <nickname or species>`.
  - `--state-at <id>`: each mon's name, species, level and alive or dead, plus badges and deaths so far, worked out
    from the log, within that id's run. A mon is tracked by `data.personality`, since nicknames can change.
  - `--graveyard`: every death in the listed runs, in order, with name, species, run and cause; names reused
    across tries are marked.
  - Some outcome events are incomplete (an `evolution` with every field null, a `level_up` with no personality).
    The script fills a gap from the next snapshot that names the mon (`party_change`, `catch`, `death`) and marks
    the value as inferred; with no such snapshot it says "unknown". It never guesses.
- It groups event types by what a story does with them:
  - **outcome** (true, cited when used): gift, catch, nickname, evolution, death, badge, whiteout, run end.
  - **drama** (true, chosen from): turn, ko, battle item, item used.
  - **scene** (moments a scene can be built on): dialogue, a map's first visit.
  - **mood**: the player's narration. Paraphrased, never passed on raw.
  - Everything else (goals, decisions, flags, plain map changes) is skipped.
- **Output** is one short line per entry, with species names looked up.
- The skill reads that output and writes **material**:
  - candidate beats, each with ids and why it might matter (a death and the turns before it, a single-digit HP
    escape, a catch that took several balls, a reused name);
  - scene openings;
  - mood as "what the player feared or hoped, as fact and feeling";
  - what the log can't tell.
- It writes no plan and no coverage list. Leaving material out is expected.

**`story-shape`**: the step that protects the essence, done with the author.
- **It starts from the teller,** not the log: the brief's premise, how the previous episode ended, and open setups
  in `invented.md`.
- **It asks the author 2–3 open questions,** such as what this episode is about for the teller.
- **It then proposes, for the author to approve or reshape:**
  - one line on what changes in the teller;
  - the log beats it needs, as constraints rather than an outline;
  - invented scenes;
  - where it breathes and where it hurts;
  - what stays unsaid;
  - the setups it pays off or plants.
- New inventions go to `invented.md` once the author confirms them. Contradictions go to `issues.md`.
- Nothing is drafted until the shape is agreed.

**`story-draft`**: writes the shape.
- It reads the shape, the brief, `invented.md` and any `voice_samples` (for voice, never facts).
- It offers alternate takes on pivotal pages, each changing one named variable.
- It stops at the shape.

**`story-review`**: reports only.
- **Lanes:**
  - **Editor:** structure and pace, through the review questions, and the brief's `conventions` as written.
  - **First-time reader:** the brief's `reader`, reporting what it felt, moment by moment.
  - **Voice:** each speaking character, against `invented.md` and `voice_samples`.
  - **Machine signals:** each finding quotes the line, says what the reader loses, and suggests what to try.
- **Smell metrics:** digits per page, the share of beats with a citation, page order against id order, repeated
  page templates. Numbers for the author, not pass/fail.
- **No automatic revision.** The author picks what to apply; `story-draft` revises on request. After two rounds,
  whatever is still open goes to the author.

**`story-continuity`**: checks facts only.
- For every cited id, `record.py --state-at` gives the state. It checks the draft, `invented.md`, the brief and any
  sibling files the author names.
- It reports contradictions with their evidence and never fixes them. Example (made up): a page shows a mon in its
  first form after its evolution id.
- **When the log contradicts itself** (a mon dies as a species it never evolved into): the issue goes to
  `issues.md` with both ids, the later entry counts, nothing blocks.
- **On outcomes the log beats the brief.** A stale fact in the brief goes to `issues.md`; a skill never edits the
  brief.

## Testing
- **`record.py`** (pytest in `tests/`):
  - Two fixture runs (so qualified ids and `--graveyard` are tested), one with a rename mid-run, an evolution, a death, a type it doesn't know, and no `segment` field.
  - Checks type grouping, `--from/--until`, `--about`, `--state-at` and species lookup.
  - Runs on a real run of about 10k events within a few seconds.
- **No story inside a skill** (pytest): fails if any proper noun from a brief or `invented.md` found in the repo
  appears under `.claude/skills/story-*`.
- **Two stories, two ROMs:** the same skills, unchanged, through the whole chain (beats, shape, draft, review,
  continuity) on a real story and on a small made-up second story. Only one ROM has real runs today, so the second
  story uses a fixture log in the pipeline's format from another ROM id, with its own `species.json`. A real
  second-ROM run replaces it when one exists.
- **Clean writing test:** a span with deaths that no one has written yet, picked at test time. Pass means quiet
  deaths in the author's own read and smell metrics close to an approved voice sample.
- **Seeded error:** a mon shown in its old form after its evolution id must be flagged (on the fixture log, since
  real evolution events can be incomplete).
- **Who judges:** the script and continuity tests pass or fail by themselves. The writing is judged by the author,
  after a fresh reviewer subagent (not `story-review`) screens it.

## Constraints
- No story-specific content in skills; no ROM-specific logic either.
- Skills read files only; they never call `nuz` tools.
- Third-party text is credited in `.claude/skills/NOTICE` (haowjy/creative-writing-skills, Apache-2.0).
- The decision is logged in `docs/decision-log.md` in the same commit as this design.

## Left to the builder
- The wording of each `SKILL.md`: steps first, reference material in `resources/`.
- The exact one-line format per event type.
- Whether review lanes run inline or as parallel subagents.

## Calls made by claude (the author can overrule any)
1. The skills know the pipeline's log format directly. A per-story mapping file is gone: the brief says which runs,
   the script knows how to read it.
2. A mon is tracked by its personality value, because nicknames change.
3. When the log contradicts itself: report it, take the later entry, never block.
4. On outcomes the log beats the brief. Skills report stale facts and never edit the brief.
5. The brief is one markdown file with front matter; the premise is free prose in the author's words.
6. Spans are set with `--from/--until`; no span field is required in the log.
7. A story may span several tries; with more than one, citations carry the run id (the user chose this).
8. Incomplete outcome events are filled from the next snapshot and marked inferred, or reported unknown.
9. Story folders sit in `docs/stories/`; the leak test scans every brief and `invented.md` there.
10. The second-ROM test uses a fixture log until a real run on another ROM exists.
11. Cut: a setup-interview skill (the brief is hand-written), a stored copy of run state (`--state-at` replaces it),
   and a separate bible skill (folded into `story-shape` and `invented.md`).
