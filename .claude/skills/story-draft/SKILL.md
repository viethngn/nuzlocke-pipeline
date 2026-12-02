---
name: story-draft
description: Use when a Nuzlocke story episode has an agreed shape and needs its pages written, when an author asks for alternate takes on a page, or when an author asks for changes to an episode draft.
---

# story-draft

Write one episode from its agreed shape, in the brief's format and voice. The shape says what the episode is; the
draft decides order, wording and what the reader sees. The run log keeps the facts true; it never decides how a
page reads.

You read files only. Never call `nuz` tools, and never edit the brief.

## Steps

1. **Find an agreed shape.** The author names the story folder and the episode; if they have not named the
   folder, ask. Never guess one under `docs/stories`. Read `<story folder>/shapes/<episode>.md`. Refuse to draft
   without an agreed shape: if the file is missing or its front matter is not `status: agreed`, say so and point
   the author to `story-shape`. Do not draft from the material, the log or a description in chat instead, even a
   "rough" or "quick" draft. If the author says they agreed the shape in conversation, ask them to confirm it, then set
   `status: agreed` and go on.

2. **Read what the draft answers to.**
   - The brief: `format`, `pov`, `conventions`, `reader`, `taste` and the premise.
   - `<story folder>/invented.md`: the canon the author confirmed.
   - The last page or scene of the episode before this one, so this one picks up where the teller was left. Ask
     the author if it is unclear which episode that is.
   - In [`../story-craft.md`](../story-craft.md): "The log is a skeleton", "A teller with wants", "Nuzlocke as a
     source of story", "Range", "Failure modes", "## Formats" and "## Citations".
   - Every file in the brief's `voice_samples`: read them for voice only, never for facts. Take sentence length, how
     often the teller jokes, how captions and bubbles sound. A name, a death or a form in a voice sample is not
     evidence of anything in this episode; facts come from the shape, `invented.md` and the log.
   - With `voice_samples` empty, ask the author before drafting for a few lines in the teller's voice, or offer a
     three-line sketch of the voice for them to approve or change. Do not draft in your own default voice.

3. **Check the beats against the log.** For each id under `## Log beats it needs`, run

   ```bash
   uv run python .claude/skills/story-beats/scripts/record.py <runs...> --state-at <id>
   ```

   with every run in the brief, oldest first, each path written out as its own argument (a list held in one shell
   variable is not split into words in zsh). Pages around that beat show each mon as alive or dead, in the form and
   with the badges the state gives. A value marked inferred or unknown is not something to settle on the page: write
   around it, or ask the author. A level is the lowest the mon can be at that point; a page may show it higher, never
   lower. A species shown as `#N` is one this ROM's data does not name: never put `#N` or an invented name for it on
   a page. Write around it, or ask the author.

4. **Write the episode** to `<story folder>/episodes/<episode>.md`, laid out exactly as the craft file's
   "## Formats" says for the brief's `format` (`## Page N` with panels `1.` to `4.`, or `## <scene title>` and
   paragraphs). Who speaks where comes from `conventions`.
   - Order follows the shape's feeling, not the ids.
   - The places the shape says breathe and hurt must read differently: in sentence length, in how close the
     telling stands, in what is shown and what is only said.
   - Invented scenes from the shape are written as openly made up: they carry no citation.
   - Cite as "## Citations" says: the ids listed under the shape's `## Log beats it needs`, where the page uses
     them. Cite an NPC line or a battle turn only when the page quotes it or turns on it. Never cite invented lines:
     an invented scene, dialogue, or a detail from `invented.md` has no id. Most panels and paragraphs have no
     citation.
   - Numbers only where they hurt.
   - Stop at the shape's end. No aftermath, teaser or closing reflection the shape did not ask for.

5. **Offer alternate takes on the pivotal pages, each changing one named variable.** The pivotal pages are the
   ones the shape names under `## Where it breathes, where it hurts`. For each, write one or two takes to
   `<story folder>/takes/<episode>.md`, never into `episodes/`, which holds only the episodes the next skill reads.
   Head each take `## Page N, take B: <variable>` (or the scene title for prose). The variable is one thing, and
   the rest of the page stays as it was: who speaks first, whether the death is shown or happens offstage, the panel
   the blow lands on, a line said or held back. A take that changes several things tells the author nothing about
   any of them.

6. **Reread once for machine signals.** Go through "Machine signals" in the craft file against the draft and fix
   what is a pattern, not a single choice. Then find the flattest page and the sentence build you used most, and
   name both to the author in step 7. The craft file's review questions belong to `story-review`: never draft
   from them, and never build a page around answering them.

7. **Hand it back.** Give the author the episode's path, the takes file, and any new invention the draft leans on
   that `invented.md` does not hold yet. Append those to `invented.md` only once the author confirms them.

## Revising

Revise only on the author's request: a take they picked, a finding from `story-review` they chose, a line they
want changed. Change what they asked for and leave the rest. A fact that no longer fits the shape goes back to
the author, not into a quiet rewrite.

## How drafts go wrong

| What happens | What to do instead |
|---|---|
| The pages walk the beats in id order. | Open where the shape says it hurts or breathes; reach back for the rest. |
| A citation on every panel or paragraph. | Cite the shape's log beats and any line the page quotes. Invented lines have none. |
| The voice drifts to your own smooth default between pages. | Reread a voice sample before each pivotal page. |
| A fact taken from a voice sample. | Check it with `--state-at`, or leave it out. |
| The draft goes past the shape: a burial, next week's hook. | Stop at the shape's end. |
| Every page has the same build: setup, beat, reaction, quip. | Vary it. Some pages hold one action across four panels, some are talk. |
