---
name: story-beats
description: Use when a Nuzlocke story needs material from a run log, before shaping or drafting an episode, or when an author asks what happened in a span of a run that a story could use.
---

# story-beats

Turn a span of a run log into **material**: a short file of what a story could use from it. Material is a pile to
choose from, not a plan. Most of the log never reaches it, and most of the material never reaches a page.

You read files only. Never call `nuz` tools, and never edit the brief.

## Steps

1. **Check the brief.** The author names the story folder; if they have not, ask. Never guess one under
   `docs/stories`. Read `<story folder>/brief.md`. Its front matter must have `runs`, `teller` and `format`,
   and every path under `runs` must be a folder with an `events.jsonl` in it (paths are relative to the repo root).
   If a field is missing or a run path does not exist, stop and ask the author for it. Do not guess a run, a teller
   or a format, and do not go on with what is there.

2. **Read the craft.** In [`../story-craft.md`](../story-craft.md), read "The log is a skeleton", "A teller with
   wants", "Nuzlocke as a source of story" and "Citations". Then read the brief's premise: what the teller wants
   and hides decides what in the log might matter.

3. **Read the span.** Pass every run in `runs`, oldest first, so ids stay qualified the same way every time. Write
   each run path out as its own argument; a list held in one shell variable is not split into words in zsh.

   ```bash
   uv run python .claude/skills/story-beats/scripts/record.py <run> [<run> ...] --from <span.from> --until <span.until>
   ```

   Leave out `--from`/`--until` when the brief has no `span`; the span is then the whole log, from the first id
   printed to the last. With more than one run, ids read `<run-id>:eNNNNNN`; with one, `eNNNNNN`. Cite them
   exactly as printed. Each line reads `<id> · <type> @ <place> · <what happened>`; the place is missing when the
   log has none, and then the material does not name one.
   - A long span: read `--kinds outcome,drama` first, then `--kinds scene,mood`. Use `--about <name>` to follow one
     mon.
   - An outcome line with `?` in it (an evolution with no target, say): run `--state-at <that id>` and read the mon
     there. A value listed under `inferred` is from a later snapshot; say so in the material. A value still
     unknown goes under "What the log can't tell".
   - A species printed as `#N` is one this ROM's data does not name. Never put `#N` or a name you made up for it
     in the material; it goes under "What the log can't tell".
   - `error: ...` (exit 2) on an id from the brief: stop and ask the author which id they meant.

4. **With more than one run, read the dead.** Run `record.py <runs...> --graveyard` for every death across the
   tries, with names reused, and `record.py <runs...> --kinds run_end,whiteout` for how each earlier try ended.
   Run `--state-at <span.from>` (with no span, the first id printed) to see who is alive and dead as the span
   opens.

5. **Write the material** to `<story folder>/material/<span-name>.md`. Use the span name the author gives, or the
   span's first and last ids (`run-b-e000400-e000900.md`); with no span, the first and last ids the log printed.
   The file has these sections, in this order:

   - `## Candidate beats`: one bullet each. What happened in plain words, its ids in brackets, and why it might
     matter to this teller. Good candidates: a death and the turns before it, an escape on single-digit HP (a turn
     line ending "left at 3 HP"), a catch that took several balls, a reused name. Several events can make one beat;
     a routine fight makes none.
   - `## Scene openings`: moments a scene could be built on: a line an NPC said (the game's text may be quoted),
     the first visit to a map, the place where something happened. One line each, with its id.
   - `## What the player felt`: the player's narration as fact and feeling, in your own words. "Before the
     rematch the player was afraid of losing a second starter [id]." Never copy the player's words, quoted or not.
     If the span has no narration, say so in one line.
   - `## Earlier tries`: only when the brief lists more than one run; leave the heading out otherwise. The
     graveyard (name, species, run, cause, id) and the names reused, with what the reuse might mean to the teller.
   - `## What the log can't tell`: what a story would need that the log does not hold: an unknown value, a gap
     between ids, a motive. These are questions for the author, not things to invent here.

6. **Hand it back.** Tell the author the file's path and the questions from the last section. When they answer,
   write each answer under its question in the material file, in their words, so the shape can read it. Stop
   there: shaping the episode is the next skill's job.

## What material is not

- **Not a plan.** No episode outline, no page order, no "open on X, then Y".
- **Not a coverage list.** Do not walk the log or account for every event. Leaving material out is expected; ten
  strong bullets beat forty thin ones.
- **Not the player's voice.** Narration is mood. It reaches the material only as fact and feeling, paraphrased.
- **Not invented.** Everything here is from the log or the brief. Ideas for scenes belong to the shaping step.

## Example

Made up; the names and ids belong to no run or fixture:

```markdown
## Candidate beats
- Wren, the Cindrel caught on the first route, dies to a trainer's Gloomrat at Lv12 in Ashfield Gym
  [run-b:e004210], three turns after a hit left it at 3 HP [run-b:e004207]. The teller swore Wren would never
  fight that gym.
```
