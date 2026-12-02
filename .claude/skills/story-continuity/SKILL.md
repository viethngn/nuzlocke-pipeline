---
name: story-continuity
description: Use when a Nuzlocke story episode has a draft and the author wants its facts checked against the run log, asks whether a page gets a mon, a death, a species or a badge wrong, or before an episode is called done.
---

# story-continuity

Check a draft's facts against the run log, and report what contradicts it. Facts only: names, species, who is alive
or dead, badges and deaths. Voice, pace and craft belong to `story-review`.

Report only; never fix. Not a word of the draft, not `invented.md`, not the brief, not "just the species name". The
author decides; `story-draft` revises on request. You read files only. Never call `nuz` tools. The one file you
write to is `<story folder>/issues.md`, and only to append, and only when there is something to append.

## Steps

1. **Read what you check.** The author names the story folder and the episode; if they have not named the
   folder, ask. Never guess one under `docs/stories`.
   - The draft: `<story folder>/episodes/<episode>.md`, or the take in `takes/` the author names.
   - `<story folder>/invented.md` and `<story folder>/brief.md` (front matter and premise). If `invented.md` is
     missing, say so in the hand-back and check without it.
   - Any sibling files the author names (another episode, a shape, notes). Check only the files named; ask if
     unsure which.
   - In [`../story-craft.md`](../story-craft.md): "## Citations" and "## Formats".

2. **List the citations.** Every `[eNNNNNN]` or `[<run-id>:eNNNNNN]`, with its page and line. When the brief lists
   more than one run, a bare id is itself a finding (the page cannot say which try it is set in).

3. **Get the state at each cited id.** Pass the brief's `runs` in the brief's order, each path written out as its
   own argument (a list held in one shell variable is not split into words in zsh):

   ```bash
   uv run python .claude/skills/story-beats/scripts/record.py <run> [<run> ...] --state-at <id>
   ```

   It prints JSON: `badges`, `deaths`, and each mon's `name`, `names` (every name it has had), `species`, `level`,
   `alive` and `inferred`. The state covers only that id's run, up to and including the id. An error means the id
   is not in the log: report the citation as broken. For earlier tries, `--graveyard` lists every death in every
   run, and `--state-at` on an id in that run gives that try's state. A species shown as `#N` is one this ROM's
   data does not name: it never belongs on a page, and neither does a name made up for it. A page that uses either
   is a finding; the species itself is reported as unknown.

4. **Compare.** Each line of the draft is checked against the state at the nearest citation in its own page or
   scene, above or below it. Pages do not run in log order, so never borrow a citation from the page before. A page
   or scene with no citation is checked only against what holds for the whole span: who is already dead at
   `span.from`, and who is still alive at `span.until`. With no span in the brief, use the first and last ids
   `record.py` prints for the run, or ask the author which moment the scene is set at. A page set in one try is
   checked against that try; memories of an earlier try are checked against that try's state and `--graveyard`.
   Check:
   - **names:** a mon called by a name it does not have yet, or no longer has;
   - **species:** a mon drawn or named in a form it is not in at that id;
   - **alive:** a dead mon who acts, or a living one mourned;
   - **badges** and **deaths:** counts and who has died so far;
   - **level:** the state's level is the lowest the mon can be there. A page level above it is not a finding; one
     below it is.

   Check `invented.md`, the brief and the named sibling files the same way, against the state at the id they
   describe, or at the span's end when they say what is true now.

5. **Report each contradiction the same way:**

   | Field | What goes in it |
   |---|---|
   | Page | `## Page N` or the scene title, and the panel or paragraph |
   | Line | the line, quoted exactly |
   | Claim | what the line says is true |
   | Log fact | what the log says, with its qid |
   | Evidence | for a recorded event (a death, an evolution, a nickname), its log line id; for the state at an id, the `--state-at` field |

   Example (made up): Page 5, panel 2, "Tallow curls up, still a little Cindrel." Claim: Tallow is a Cindrel. Log
   fact: Tallow is a Cindrake at `run-b:e000812`, evolved at `run-b:e000790`. Evidence: `--state-at
   run-b:e000812` gives `"species": "Cindrake"`.

   `inferred` lists only the fields no event up to the id has recorded yet; once a later snapshot records a value, it
   is a plain log fact. An `inferred` or `unknown` value is reported as such, never as a contradiction. Say "the log
   infers Cindrake here from a later snapshot" or "the log cannot say which form Tallow is in", and let the author
   judge.

   What the log does record still counts. Between an evolution and the next snapshot of that mon, the new species is
   inferred or unknown, but the evolution event itself is a fact: a page showing the old form after it is a
   contradiction. Read the log line (`record.py <runs...> --about <name>`) to find the event, then report the old
   form as the contradiction and the new form as inferred or unknown. The same holds for a level: a page level below
   a recorded level is wrong, even if the current level is inferred.

   Lines with no fact the log holds (feelings, weather, invented scenes) are not findings. Say which pages had no
   contradictions.

6. **Append to `issues.md`**, one entry each, with the ids, creating the file only when there is an entry to
   write:
   - **The log contradicts itself** (a mon dies as a species it never evolved into, a name used before the
     nickname event): log both ids. The later entry counts; check the draft against it. Never block the check on
     it.
   - **A stale fact in the brief** (the premise says a mon lives and the log has it die): the log beats the brief
     on outcomes. Write the brief's words, the log fact and its qid. Never edit the brief; the author does.

7. **Hand it back.** The contradictions, most costly first (a dead mon alive beats a wrong level), then the
   `inferred`/`unknown` notes, then what went to `issues.md`. Stop there.

## How checks go wrong

| What happens | What to do instead |
|---|---|
| You fix the species in the draft "since it is obviously wrong". | Report it. The author or `story-draft` changes it. |
| An inferred species that differs from the page is called a contradiction. | Report it as inferred. Only what the log records (the evolution happened, the old form is gone) is a contradiction. |
| An `inferred` flag makes you drop a page that shows a mon before an evolution it has had. | The evolution event is recorded; the old form after it is a contradiction. |
| The brief says one thing, the log another, and you follow the brief. | The log wins on outcomes; the stale brief fact goes to `issues.md`. |
| The log disagrees with itself and you stop to ask. | Log both ids in `issues.md`, use the later entry, carry on. |
| A page set in a later try is checked against a mon of the same name from an earlier try. | `--state-at` is per run: use the id's own run. Reused names are separate mons. |
| A finding says "page 3 gets the evolution wrong" with no line or id. | Quote the line and give the qid and the evidence. |
