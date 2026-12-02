# Nuzlocke Story-Writing Skills Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Five project skills (`story-beats`, `story-shape`, `story-draft`, `story-review`, `story-continuity`) and a
shared craft file that turn an author's brief plus one or more Nuzlocke run logs into a story that reads as authored.

**Architecture:** Two small deterministic scripts do the counting: `record.py` reads run logs and `metrics.py` measures
a draft. Everything else is `SKILL.md` instructions that read the brief, the craft file and the script output. Skills
read files only. They never call `nuz` tools and hold no story-specific content.

**Tech Stack:** Python 3 standard library only (run with `uv run python`), pytest, Claude Code project skills in
`.claude/skills/`.

**Spec:** `docs/superpowers/specs/2026-12-02-story-writing-skills-design.md` (D-296). Read it before any task.

## Global Constraints
- No story-specific content in any skill file: no real teller, cast, run id, place from a real story, or example
  from a real comic. Examples are made up. Nuzlocke genre terms are allowed.
- No ROM-specific logic. The rom dir is `run_dir.parent.parent`; species names come from
  `<rom dir>/extracted/species.json` (`{"258": {"name": ...}}`).
- Scripts use only the standard library. No new dependencies.
- Citations are `[eNNNNNN]` with one run, or `[<run-id>:eNNNNNN]` when the brief lists more than one run. They sit
  at the end of a line, outside the text the reader sees.
- The bar that outranks everything: output never reads as AI- or machine-made. Craft rules are review questions, never
  a drafting template.
- Third-party text (haowjy/creative-writing-skills, Apache-2.0) is credited in `.claude/skills/NOTICE`.
- Every ruling made while building is appended to `docs/decision-log.md` (next free `D-NNN`) in the same commit.
- Every `SKILL.md` is written with the `superpowers:writing-skills` skill. Use `codegraph explore` before reading
  repo code.

## Review Focus
1. An `evolution` event with `to_species: null`, or a `level_up` with `personality: null`. `--state-at` must fill
   these from later snapshots and mark them inferred, or say `unknown`. It must never crash or guess. (Task 2)
2. Two runs whose ids collide (both start at `e000000`). A bare id with more than one run must be refused with a
   clear message, not silently resolved to the first run. (Task 1)
3. A run folder whose rom dir has no `extracted/species.json`. Lines print `#<id>` for species and say so once.
   They do not crash. (Task 1)
4. A brief whose `runs:` path does not exist, or a brief missing a required field (`runs`, `teller`, `format`).
   The skill names the missing input and asks for it; it never improvises. (Tasks 3 and 4, in SKILL.md text and the
   checklist test)
5. A draft with no citations at all, or prose with no page headings. `metrics.py` reports zeros and one "page" for
   the whole text, and does not crash. (Task 6)

---

## File Structure
```
.claude/skills/
  NOTICE                                   # credits haowjy/creative-writing-skills (Apache-2.0)
  story-craft.md                           # shared craft file, read by every story skill
  story-beats/SKILL.md
  story-beats/scripts/record.py            # run logs -> lines, state, graveyard
  story-beats/resources/brief-template.md  # blank brief
  story-beats/resources/brief-example.md   # made-up filled brief
  story-shape/SKILL.md
  story-draft/SKILL.md
  story-review/SKILL.md
  story-review/scripts/metrics.py          # smell metrics for a draft
  story-continuity/SKILL.md
tests/
  test_story_record.py
  test_story_metrics.py
  test_story_skills.py                     # leak test + skill structure checks
  fixtures/story/roms/fixture-rom-a/extracted/species.json
  fixtures/story/roms/fixture-rom-a/runs/try-1/events.jsonl
  fixtures/story/roms/fixture-rom-a/runs/try-2/events.jsonl
  fixtures/story/roms/fixture-rom-b/runs/solo-1/events.jsonl   # second ROM, no species.json
docs/stories/README.md                     # what a story folder holds
```
Tests load the scripts by path with `importlib.util.spec_from_file_location`, because `.claude/skills` is not a
package.

---

### Task 1: `record.py`: load runs, qualified ids, groups, lines, filters

**Files:**
- Create: `.claude/skills/story-beats/scripts/record.py`
- Create: fixtures under `tests/fixtures/story/` (see File Structure)
- Test: `tests/test_story_record.py`

**Fixture content** (made-up mons, real event shapes from the pipeline's log):
- `fixture-rom-a/extracted/species.json`: ids `"1"` Sproutling, `"2"` Sprouthorn, `"3"` Pebblet, `"4"` Gustling.
- `try-1`, 8 events:
  - `e000000` narration;
  - `e000001` gift (species 3, nickname "Pebblet", personality 11);
  - `e000002` nickname (personality 11, name "Flint");
  - `e000003` map_enter `first_visit: true`;
  - `e000004` map_enter `first_visit: false`;
  - `e000005` goal_start;
  - `e000006` death of Flint (cause attacker species "Gustling", trainer "Rival Ash");
  - `e000007` run_end lost.
- `try-2`, 12 events:
  - `e000000` gift (species 1, nickname "Moss", personality 21, level 5);
  - `e000001` catch (species 3, nickname "Flint", personality 22, level 4): a name reused from try-1;
  - `e000002` level_up (mon "Moss", level 6, personality 21);
  - `e000003` dialogue (two lines);
  - `e000004` turn;
  - `e000005` ko;
  - `e000006` evolution (personality 21, `to_species: null`, `from: "Sproutling"`);
  - `e000007` level_up (mon "Moss", level 7, `personality: null`);
  - `e000008` party_change added `[{personality 21, species 2, nickname "Moss", level 7}]`;
  - `e000009` badge 1;
  - `e000010` an unknown type `weather`;
  - `e000011` death of Flint (personality 22).
  - No event in `try-2` has a `segment` key.
- `fixture-rom-b/runs/solo-1`, 3 events: gift, catch, badge, with species ids that have no names file.

**Interfaces:**
- Produces (module `record`):
  - `GROUPS: dict[str, frozenset[str]]`:
    - `outcome`: gift, catch, nickname, evolution, death, badge, whiteout, run_end;
    - `drama`: turn, ko, battle_item, item_used;
    - `scene`: dialogue, map_enter;
    - `mood`: narration.
  - `load_runs(run_dirs: list[Path]) -> list[dict]`: events in brief order (run by run, file order). Each gets
    `run` (the folder name) and `qid` (a bare id with one run, `run:id` with more).
  - `group_of(ev: dict) -> str | None`: `map_enter` counts as `scene` only when `data.first_visit` is true;
    unlisted types return None.
  - `species_names(run_dir: Path) -> dict[int, str]`: empty dict if the file is missing.
  - `resolve(ref: str, events: list[dict]) -> int`: index of the event. It raises `ValueError` naming the runs
    when a bare id is given with more than one run, or when the id is unknown.
  - `line(ev: dict, names: dict[int, str]) -> str`: `qid · type · text`. Species ids are shown as names, or `#<id>`
    when there's no name.
  - `select(events, start=None, until=None, kinds=None, about=None) -> list[dict]`: `kinds` takes group names or
    type names; `about` matches a nickname (any name the mon has had) or a species name, case-insensitive. The
    default is every grouped event.
  - CLI `main(argv: list[str]) -> int`: `record.py RUN_DIR [RUN_DIR ...] [--from ID] [--until ID] [--kinds a,b]
    [--about X]`. It prints one line per event.

- [ ] **Step 1: Write the fixtures and the failing tests**

```python
def test_qids_bare_for_one_run_qualified_for_two():
    one = record.load_runs([TRY1]); assert one[0]["qid"] == "e000000"
    two = record.load_runs([TRY1, TRY2]); assert two[-1]["qid"] == "try-2:e000011"

def test_bare_id_with_two_runs_is_refused():
    evs = record.load_runs([TRY1, TRY2])
    with pytest.raises(ValueError, match="try-1.*try-2"): record.resolve("e000003", evs)

def test_groups_skip_noise_and_repeat_visits():
    evs = record.select(record.load_runs([TRY1]))
    assert [e["id"] for e in evs] == ["e000000", "e000001", "e000002", "e000003", "e000006", "e000007"]

def test_unknown_type_and_missing_segment_do_not_crash():
    assert record.group_of({"type": "weather", "data": {}}) is None
    assert record.select(record.load_runs([TRY2]))  # no segment key anywhere

def test_line_names_species_and_falls_back_to_id():
    evs = record.load_runs([TRY2]); names = record.species_names(TRY2)
    assert "Pebblet" in record.line(evs[1], names) and "Flint" in record.line(evs[1], names)
    solo = record.load_runs([SOLO]); assert "#" in record.line(solo[0], record.species_names(SOLO))

def test_from_until_and_about():
    evs = record.load_runs([TRY1, TRY2])
    got = record.select(evs, start="try-2:e000000", until="try-2:e000003")
    assert [e["qid"] for e in got][0] == "try-2:e000000" and got[-1]["qid"] == "try-2:e000003"
    flint = record.select(evs, about="flint")
    assert {e["run"] for e in flint} == {"try-1", "try-2"}   # nickname history counts

def test_cli_prints_lines(capsys):
    assert record.main([str(TRY1), "--kinds", "outcome"]) == 0
    assert "death" in capsys.readouterr().out
```

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/test_story_record.py -v`
Expected: FAIL (`record.py` doesn't exist).

- [ ] **Step 3: Implement the interfaces above in `record.py`**

Lines per type: keep each to one short sentence. Death names the killer's species and the trainer, if any. Dialogue
shows its first two lines. Turn shows only the move used. Narration is printed raw here (the skill paraphrases it,
not the script).

- [ ] **Step 4: Run the tests and see them pass**

Run: `uv run pytest tests/test_story_record.py -v`
Expected: PASS.

- [ ] **Step 5: Speed check on a real run (read-only)**

Run: `time uv run python .claude/skills/story-beats/scripts/record.py ../../../roms/seaglass-3.0-b9f4d332/runs/tides-05 > /dev/null`
Expected: under 5 seconds. If this worktree has no real runs, point it at the main checkout's `roms/` instead.

- [ ] **Step 6: Commit**

```bash
git add .claude/skills/story-beats/scripts/record.py tests/test_story_record.py tests/fixtures/story
git commit -m "feat: story record.py reads run logs into story lines"
```

### Task 2: `record.py`: `--state-at` and `--graveyard`

**Files:**
- Modify: `.claude/skills/story-beats/scripts/record.py`
- Test: `tests/test_story_record.py`

**Interfaces:**
- Consumes: `load_runs`, `resolve`, `species_names` from Task 1.
- Produces:
  - `state_at(events, ref: str, names) -> dict`:
    - Shape: `{"run": str, "at": qid, "badges": int, "deaths": int, "mons": [mon]}`.
    - `mon` is `{"key": personality, "name": str, "names": [str], "species": str, "level": int | None, "alive": bool, "inferred": [field], "first": qid}`.
    - It covers only the run that `ref` belongs to, up to and including `ref`.
  - `graveyard(events, names) -> list[dict]`:
    - Every death in brief order, as `{"qid", "run", "name", "species", "level", "cause": str, "reused": bool}`.
    - `reused` is true when another mon in the listed runs had the same name.
  - CLI flags: `--state-at ID` (prints JSON), `--graveyard` (prints one line per death).

**Inference rules (from the spec):**
- A mon is keyed by `data.personality`.
- A `level_up` whose personality is null is matched by `data.mon` to the mon currently holding that name. It is
  marked `inferred: ["level"]`.
- An `evolution` with no `to_species` takes its species from the first later event in the same run that names that
  personality with a species. That can be a `party_change` added/removed entry, a `death` or a `catch`, even past
  `ref`. It is marked `inferred: ["species"]`. With no such event, the species is `"unknown"`.
- When two entries disagree, the later one counts.

- [ ] **Step 1: Write the failing tests**

```python
def test_state_tracks_rename_level_and_evolution_inference():
    evs = record.load_runs([TRY1, TRY2]); names = record.species_names(TRY2)
    s = record.state_at(evs, "try-2:e000009", names)
    moss = next(m for m in s["mons"] if m["key"] == 21)
    assert moss["species"] == "Sprouthorn" and "species" in moss["inferred"]
    assert moss["level"] == 7 and "level" in moss["inferred"]
    assert s["badges"] == 1 and s["deaths"] == 0

def test_state_is_per_run_and_stops_at_ref():
    evs = record.load_runs([TRY1, TRY2]); names = record.species_names(TRY1)
    s = record.state_at(evs, "try-1:e000002", names)
    assert [m["name"] for m in s["mons"]] == ["Flint"] and s["mons"][0]["names"] == ["Pebblet", "Flint"]
    assert s["mons"][0]["alive"]

def test_evolution_with_no_later_snapshot_is_unknown():
    evs = record.load_runs([TRY2])[:7]   # cut the log before the party_change
    s = record.state_at(evs, "e000006", record.species_names(TRY2))
    assert next(m for m in s["mons"] if m["key"] == 21)["species"] == "unknown"

def test_graveyard_across_tries_marks_reused_names():
    evs = record.load_runs([TRY1, TRY2]); g = record.graveyard(evs, record.species_names(TRY1))
    assert [d["qid"] for d in g] == ["try-1:e000006", "try-2:e000011"] and all(d["reused"] for d in g)
    assert "Gustling" in g[0]["cause"]
```

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/test_story_record.py -v -k "state or graveyard"`
Expected: FAIL (`state_at` isn't defined).

- [ ] **Step 3: Implement `state_at`, `graveyard` and the two CLI flags**

- [ ] **Step 4: Run all the record tests**

Run: `uv run pytest tests/test_story_record.py -v`
Expected: PASS.

- [ ] **Step 5: Spot-check a real run**

Run `--state-at` at the last event of a real run that ends in a loss, and `--graveyard` over every try of one story
(the main checkout's `roms/*/runs/`).

Expected:
- The death count equals the number of `death` events.
- No crash.
- Any `"unknown"` species is listed in the report.

- [ ] **Step 6: Commit**

```bash
git add .claude/skills/story-beats/scripts/record.py tests/test_story_record.py
git commit -m "feat: record.py --state-at and --graveyard with inferred gaps"
```

### Task 3: The shared craft file, brief template and leak test

**Files:**
- Create: `.claude/skills/story-craft.md`, `.claude/skills/NOTICE`
- Create: `.claude/skills/story-beats/resources/brief-template.md`, `.claude/skills/story-beats/resources/brief-example.md`
- Create: `docs/stories/README.md`
- Test: `tests/test_story_skills.py`

**Interfaces:**
- Produces:
  - Headings in `story-craft.md` that the skills cite by name: `## The log is a skeleton`, `## A teller with wants`,
    `## Nuzlocke as a source of story`, `## Failure modes`, `## Machine signals`, `## Review questions`,
    `## Formats`, `## Citations`.
  - Brief front-matter fields: `runs` (required, a list), `span`, `teller` (required), `pov`, `format` (required,
    `panel-4` or `prose`), `conventions`, `reader`, `taste`, `voice_samples`.
  - Draft format for `metrics.py` (Task 6), stated under `## Formats`:
    - `## Page N` headings with numbered panels `1.` to `4.` for panel-4.
    - `## <scene title>` headings with paragraphs for prose.

**Content source:** the spec's "`story-craft.md`" section. Write it as craft guidance in plain prose with made-up
Nuzlocke examples; do not copy the spec's bullet structure verbatim. Port the ten failure modes, the machine
signals and the reader reward channels from upstream (`https://github.com/haowjy/creative-writing-skills`), credited
in `NOTICE`.

- [ ] **Step 1: Write the failing tests**

```python
REAL_NAMES = proper nouns from docs/stories/*/brief.md and invented.md (capitalised words not at a sentence
             start), plus every run id under roms/*/runs/ and every run.json "story" value
def test_no_story_content_in_skills():
    text = all files under .claude/skills/story-* and story-craft.md
    assert not [n for n in REAL_NAMES if re.search(rf"\b{re.escape(n)}\b", text)]

def test_craft_file_has_the_sections_skills_cite(): every Interfaces heading above is present
def test_brief_template_has_required_fields(): runs, teller and format appear in its front matter
def test_brief_example_is_made_up(): its runs point at tests/fixtures/story/... paths
```
Turn these into real pytest code. The leak test must work when `docs/stories/` is empty (it then checks only run
ids and story names).

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/test_story_skills.py -v`
Expected: FAIL (the files don't exist).

- [ ] **Step 3: Write `story-craft.md`, `NOTICE`, the brief template, the made-up example and `docs/stories/README.md`**

The README says:
- A story folder is `docs/stories/<story-id>/`.
- It holds `brief.md`, `invented.md`, `issues.md` and the episode files.
- Story folders are tracked in git.

- [ ] **Step 4: Run the tests and see them pass**

Run: `uv run pytest tests/test_story_skills.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add .claude/skills/story-craft.md .claude/skills/NOTICE .claude/skills/story-beats/resources docs/stories tests/test_story_skills.py
git commit -m "feat: shared story craft file, brief template and leak test"
```

### Task 4: `story-beats` skill

**Files:**
- Create: `.claude/skills/story-beats/SKILL.md`
- Test: `tests/test_story_skills.py` (add a structure check)

**Interfaces:**
- Consumes: the `record.py` CLI (Tasks 1–2), the brief fields (Task 3), and `story-craft.md`.
- Produces: `<story folder>/material/<span-name>.md` with these sections:
  - `## Candidate beats`, each with qids and why it might matter;
  - `## Scene openings`;
  - `## What the player felt`, with mood paraphrased as fact and feeling and no raw quotes;
  - `## Earlier tries` (graveyard and reused names, only when more than one run);
  - `## What the log can't tell`.

**SKILL.md must say:**
- First check that the brief has `runs`, `teller` and `format`, and that every run path exists. If any is missing,
  stop and ask the author.
- Run `record.py` over the span.
- Never write a plan or a coverage list; leaving material out is expected.
- Never pass narration on raw.

- [ ] **Step 1: Add a failing structure test**: every `story-*/SKILL.md` has front matter with `name` and
  `description`, and `story-beats/SKILL.md` names `record.py`, the five output headings above, and the
  missing-input stop.
- [ ] **Step 2: Run it**. `uv run pytest tests/test_story_skills.py -v`: FAIL.
- [ ] **Step 3: Write `SKILL.md`** with `superpowers:writing-skills`. Steps come first; reference material is a link
  to `story-craft.md`.
- [ ] **Step 4: Run the tests**: PASS.
- [ ] **Step 5: Dry run on the fixture.** A fresh subagent uses the skill on `brief-example.md`. The material it
  produces cites `try-2:e000011` and lists Flint under earlier tries.
- [ ] **Step 6: Commit** `feat: story-beats skill`.

### Task 5: `story-shape` and `story-draft` skills

**Files:**
- Create: `.claude/skills/story-shape/SKILL.md`, `.claude/skills/story-draft/SKILL.md`
- Test: `tests/test_story_skills.py` (add structure checks)

**Interfaces:**
- Consumes: material files (Task 4), the brief, `invented.md`, `story-craft.md`.
- Produces:
  - `story-shape` writes `<story folder>/shapes/<episode>.md` with:
    - `## What changes in the teller` (one line);
    - `## Log beats it needs` (qids, as constraints);
    - `## Invented scenes`;
    - `## Where it breathes, where it hurts`;
    - `## What stays unsaid`;
    - `## Setups`.
    
    It appends confirmed inventions to `invented.md` and contradictions to `issues.md`.
  - `story-draft` writes `<story folder>/episodes/<episode>.md` in the brief's format, following `## Formats` and
    `## Citations`.

**SKILL.md must say:**
- **story-shape:**
  - Start from the teller (premise, the previous episode's ending, open setups), not from the log.
  - Ask the author 2–3 open questions before proposing.
  - Never write the draft until the author agrees the shape.
- **story-draft:**
  - Refuse without an agreed shape.
  - Read `voice_samples` for voice only, never facts.
  - Offer alternate takes on pivotal pages, each changing one named variable.
  - Stop at the shape's end.
  - Never cite invented lines.

- [ ] **Step 1: Add failing structure tests** for both skills: the output headings and each "never" rule above.
- [ ] **Step 2: Run them**: FAIL.
- [ ] **Step 3: Write both `SKILL.md`s** with `superpowers:writing-skills`.
- [ ] **Step 4: Run the tests**: PASS.
- [ ] **Step 5: Commit** `feat: story-shape and story-draft skills`.

### Task 6: `metrics.py` and the `story-review` skill

**Files:**
- Create: `.claude/skills/story-review/scripts/metrics.py`, `.claude/skills/story-review/SKILL.md`
- Test: `tests/test_story_metrics.py`

**Interfaces:**
- Produces:
  - `metrics(text: str) -> dict`, with these keys:
    - `pages`: int;
    - `digits_per_page`: float (digits outside citations);
    - `cited_share`: float (panels or paragraphs with a citation, over all panels or paragraphs);
    - `log_order_share`: float (adjacent cited pairs in rising log order, over all adjacent cited pairs; 0 when
      there are fewer than 2 citations);
    - `top_template_share`: float (the share of pages sharing the most common signature; a signature is a tuple
      per panel or paragraph of (has citation, has a digit, has quoted speech)).
  - CLI: `metrics.py DRAFT [--runs a,b]` prints the dict as JSON. `--runs` gives the brief's run order, for
    ordering qualified ids.

- [ ] **Step 1: Write the failing tests**

```python
def test_log_walk_draft_smells():
    d = page(1, ["Moss wakes [e000001]", "Lv 5 [e000002]", "3 turns [e000004]", "KO 12 HP [e000005]"]) * 3
    m = metrics.metrics(d)
    assert m["cited_share"] == 1.0 and m["log_order_share"] >= 0.75 and m["top_template_share"] == 1.0

def test_authored_draft_reads_clean():
    m = metrics.metrics(AUTHORED)  # made-up 2 pages, 1 citation, no digits outside citations
    assert m["digits_per_page"] == 0 and m["cited_share"] <= 0.25

def test_empty_and_headingless_text():
    assert metrics.metrics("")["pages"] == 0
    m = metrics.metrics("Just prose.\n\nMore prose."); assert m["pages"] == 1 and m["cited_share"] == 0
```

- [ ] **Step 2: Run them**: `uv run pytest tests/test_story_metrics.py -v`. FAIL.
- [ ] **Step 3: Implement `metrics.py`.**
- [ ] **Step 4: Run them**: PASS.
- [ ] **Step 5: Write `story-review/SKILL.md`** with `superpowers:writing-skills`. It must:
  - Run four lanes: the editor, the brief's `reader` as a first-time reader, voice against `invented.md` and
    `voice_samples`, and machine signals.
  - Make every finding quote the line, say what the reader loses, and suggest what to try.
  - Print `metrics.py` output as numbers for the author, never as pass/fail.
  - Never revise. After two rounds, what's still open goes to the author.
  
  Add the matching structure test to `tests/test_story_skills.py`.
- [ ] **Step 6: Run all story tests**: `uv run pytest tests/test_story_*.py -v`. PASS.
- [ ] **Step 7: Commit** `feat: story-review skill with smell metrics`.

### Task 7: `story-continuity` skill and the seeded error

**Files:**
- Create: `.claude/skills/story-continuity/SKILL.md`
- Create: `tests/fixtures/story/seeded-error-draft.md`: a made-up panel-4 draft that shows Moss as a Sproutling on a
  page cited `[try-2:e000009]`.
- Test: `tests/test_story_skills.py` (structure check), `tests/test_story_record.py` (the state the check relies on)

**Interfaces:**
- Consumes: `record.py --state-at` (Task 2).
- Produces: a report of contradictions, each with the page, the quoted line, the claim, the log fact and its qid,
  and the evidence. Record self-contradictions and stale brief facts are appended to `issues.md`.

**SKILL.md must say:**
- For every cited id, run `--state-at` and compare names, species, alive/dead, badges and deaths.
- Check the draft, `invented.md`, the brief and any sibling files the author names.
- Report only; never fix.
- When the log contradicts itself: log both ids in `issues.md`, the later entry counts, never block.
- The log beats the brief on outcomes; never edit the brief.
- An `inferred` or `unknown` value is reported as such, never as a contradiction.

- [ ] **Step 1: Add a failing test**: `state_at(evs, "try-2:e000009")` gives Moss's species as `Sprouthorn`
  (already true from Task 2; this pins the fact the seeded error depends on). Add a structure test for the six rules
  above.
- [ ] **Step 2: Run them**: the structure test FAILS.
- [ ] **Step 3: Write `SKILL.md`** with `superpowers:writing-skills`.
- [ ] **Step 4: Run the tests**: PASS.
- [ ] **Step 5: Seeded error dry run.** A fresh subagent runs the skill on `seeded-error-draft.md` with
  `brief-example.md`.
  Expected: it flags Moss as Sproutling against Sprouthorn at `try-2:e000009` and edits nothing.
- [ ] **Step 6: Commit** `feat: story-continuity skill`.

### Task 8: End-to-end checks

**Files:**
- Create: `tests/fixtures/story/brief-rom-b.md`: a made-up prose, close-third brief on `fixture-rom-b/runs/solo-1`
  with no teller (`teller: none`).
- Modify: `docs/decision-log.md` for any ruling made during these checks.

- [ ] **Step 1: Second story, second ROM.** A fresh subagent runs beats → shape → draft → review → continuity on
  `brief-rom-b.md`. Unknown species print as `#id` and the chain still completes. No skill file changes.
- [ ] **Step 2: Real story, clean writing test.**
  - The author picks a span with deaths that no one has written yet, from a real story folder they create in
    `docs/stories/`.
  - Run the full chain with the author in the loop.
  - A fresh reviewer subagent (not `story-review`) screens the draft for machine signals first. Then the author
    judges.
  - Pass means:
    - quiet deaths in the author's own read;
    - `metrics.py` numbers close to an approved voice sample's.
- [ ] **Step 3: Leak test after real use.** `uv run pytest tests/test_story_skills.py -v` passes with the real
  story folder present.
- [ ] **Step 4: Full test suite.** `uv run pytest`: PASS.
- [ ] **Step 5: Commit** `test: story skills end to end` with any decision-log entries.
