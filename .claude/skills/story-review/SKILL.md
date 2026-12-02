---
name: story-review
description: Use when a Nuzlocke story episode has a draft and the author wants it reviewed, asks how a page reads, or asks whether a draft reads as machine-made.
---

# story-review

Read one episode draft and report what works against it. The author decides what changes; `story-draft` makes the
changes on request. You never revise: not a line, not a typo, not "just to show what I mean".

You read files only. Never call `nuz` tools, and never edit the draft, the brief or `invented.md`.

## Steps

1. **Read what the draft answers to.** The author names the story folder and the episode; if they have not named
   the folder, ask. Never guess one under `docs/stories`.
   - The draft: `<story folder>/episodes/<episode>.md`. Takes in `takes/` are reviewed only when the author names
     one.
   - The brief: `reader`, `conventions`, `pov`, `taste`, `voice_samples`, and the premise.
   - `<story folder>/invented.md`, the canon the author confirmed, and the shape in
     `<story folder>/shapes/<episode>.md`.
   - In [`../story-craft.md`](../story-craft.md): "Range", "Failure modes", "Machine signals", "Review questions"
     and "## Formats".

2. **Run the metrics.**

   ```bash
   uv run python .claude/skills/story-review/scripts/metrics.py <story folder>/episodes/<episode>.md --runs <run-id>,<run-id>
   ```

   `--runs` takes the run folder names from the brief's `runs`, in the brief's order. They give:

   | Key | What it counts |
   |---|---|
   | `pages` | pages or scenes |
   | `digits_per_page` | numbers outside citations, per page |
   | `cited_share` | panels or paragraphs with a citation, over all of them |
   | `log_order_share` | neighbouring citations that go up in log order, over all neighbouring pairs |
   | `top_template_share` | pages sharing the most common build (citation, number, speech per panel or paragraph) |

   Print them as numbers for the author, never as pass/fail, and never with a target. A high `log_order_share` on a
   three-citation episode means little; on thirty it says the pages may walk the log. Use the numbers to decide
   where to look in the machine signals lane, and say what you found there, not what the number "means".

3. **Run four lanes.** Each lane reads the whole draft on its own terms. They can run one after another or as
   separate reviewers; keep their findings apart either way.
   - **Editor.** Structure and pace, through the craft file's review questions: which reward each page gives, what
     the reader would lose if a beat went, what stays unsaid. Check the brief's `conventions` as written (who speaks
     in captions, bubbles, thought).
   - **First-time reader.** Read as the brief's `reader`, knowing nothing but the earlier episodes. Report what you
     felt, moment by moment: where you leaned in, where you skimmed, where you were lost. No advice in this lane.
   - **Voice.** Each speaking character against `invented.md` and the `voice_samples`. Does the teller sound like
     the samples? Could two characters swap lines and nobody notice?
   - **Machine signals.** The craft file's list, and its Nuzlocke ones, against the page. One instance can be a
     choice; report patterns.

4. **Write each finding the same way.** Quote the line, say what the reader loses, and suggest what to try. A
   finding with no quote is an impression; leave it out or find the line. The suggestion is a direction ("try
   letting the panel hold on the empty ball"), never a rewritten line. The first-time reader lane is the
   exception: its findings quote the line and say what the reader felt there, with no suggestion.

5. **Hand it back.** Give the author the metrics, then the findings by lane, most costly first. Say which pages read
   well and why, so a revision doesn't sand them down. Stop there: the author picks what to apply.

## Rounds

The author may ask for a second review after `story-draft` revises. Review only what changed and what the author
asks about. After two rounds, what is still open goes to the author as a short list, with the quotes, and you stop
reviewing that episode until they ask again.

## How reviews go wrong

| What happens | What to do instead |
|---|---|
| The metrics come back as a verdict ("fails on citations"). | Give the numbers plain, then what the page shows. |
| A finding says "the pacing feels off" with no line. | Quote the line where it goes off. |
| You fix the line yourself to show the point. | Suggest what to try. The author or `story-draft` writes it. |
| Every finding is about machine signals. | Run all four lanes; a clean page can still give the reader nothing. |
| The reader lane gives advice. | Report what you felt and where. Advice belongs to the editor. |
| A third and fourth round chase the same note. | After two rounds, hand it to the author. |
