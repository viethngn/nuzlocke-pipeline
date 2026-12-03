---
name: story-shape
description: Use when a Nuzlocke story's next episode needs to be worked out with its author before any page is written, when material from a run span exists but nobody has said what the episode is about, or when an author asks to plan, outline or reshape an episode.
---

# story-shape

Work out with the author what one episode is: what changes in the teller, which run facts it must respect, what is
invented around them, and what it leaves unsaid. The result is a **shape**, a short file the draft is written from.
A shape is not an outline. It holds constraints and intentions, and leaves order and wording to the draft.

This is the step that keeps pages from reading like a log with dialogue added. Start from the teller, not from the
log. You read files only. Never call `nuz` tools, and never edit the brief.

## Steps

1. **Check the inputs.** The author names the story folder and the episode (`ep-04`, or a title); if they have not
   named the folder, ask. Never guess one under `docs/stories`. Read `<story folder>/brief.md`: its front matter
   must have `runs`, `teller` and `format`. Find the material for this episode's span in `<story folder>/material/`:
   the file named after the span, or with no span, the only file there. When several could fit, ask the author
   which. If the brief is missing a field, or there is no material, stop and ask the author. Offer `story-beats`
   for missing material; do not read the log raw instead.

2. **Read the craft.** In [`../story-craft.md`](../story-craft.md), read "The log is a skeleton", "A teller with
   wants", "Nuzlocke as a source of story", "Range" and "Failure modes".

3. **Start from the teller.** Before the material, read in this order:
   - the brief's premise: what the teller wants, what they hide, why this run matters to them;
   - the previous episode's ending: the last page or scene of the episode before this one in
     `<story folder>/episodes/`; ask the author if it is unclear which that is. With no earlier episode, the premise
     is where the teller stands;
   - open setups: anything in `invented.md`, or in an earlier shape's `## Setups`, planted and not yet paid off.

   Only then read the material, with the author's answers written under its questions. Read it asking what in
   this span would press on that teller, not what happened first.

4. **Ask the author 2–3 open questions, and nothing else yet.** Questions about the teller and the episode, that
   only the author can answer and that have no menu of answers. These only show the kind of question: "What does
   this episode cost the teller?", "Is there anything from the last episode they are still avoiding?" Write your
   own, for this teller and this span. Not yes/no, not "A or B?", and no proposal tucked inside a question. Wait
   for the answers. If an answer settles something the brief left open, ask whether it belongs in `invented.md`;
   on a yes, it goes there in step 6.

5. **Propose the shape.** Write it to `<story folder>/shapes/<episode>.md` with front matter `status: proposed`,
   and show it to the author. The sections, in this order:

   - `## What changes in the teller`: one line. Where the teller is at the end that they were not at the start.
   - `## Log beats it needs`: the run facts the episode must hold, each with its ids as `record.py` printed them.
     These are constraints, not a sequence: the draft decides order, and whether a beat is shown, told later or
     happens offstage. Few beats; leaving material out is expected.
   - `## Invented scenes`: what is made up around the facts, one line each, marked as invented. No ids.
   - `## Where it breathes, where it hurts`: where the episode slows down and where it lands its blow. Name the
     pivotal moment or moments; the draft offers alternate takes there.
   - `## What stays unsaid`: what the teller does not say, and what the episode does not resolve.
   - `## Setups`: setups it pays off (from `invented.md` or an earlier shape) and setups it plants.

   The author approves, cuts or reshapes. Revise the file until they say it is agreed, then set `status: agreed`.
   Any later edit to an agreed shape sets it back to `status: proposed` until the author agrees again.
   Never write the draft until the author agrees the shape. Agreement is the author's word in this conversation,
   not your reading of their silence.

6. **Record what the author confirmed.**
   - Append each invention the author confirmed (a personality, a running joke, a voice note, a place the teller
     keeps going back to) to `<story folder>/invented.md`, one line each, with the episode it came from. Only what
     they confirmed; a proposal they did not comment on stays in the shape.
   - Append each contradiction you found to `<story folder>/issues.md`, with both sources: material against brief,
     `invented.md` against the log, a log entry against another. On outcomes the log wins; do not bend it, and do
     not fix the brief.

7. **Hand it back.** Tell the author the shape's path and that `story-draft` writes from it. Stop there.

## How shapes go wrong

| What happens | What to do instead |
|---|---|
| The shape is the material in order, one beat per candidate. | Keep the beats that press on the teller; drop the rest. |
| You propose before asking, or ask questions with the answer built in. | Ask first. Let the answers change what you would have proposed. |
| Every section gets the same weight and length. | Some episodes are one invented scene and a single beat. Write what this one needs. |
| "What stays unsaid" says nothing is left unsaid, or explains the subtext. | Name the thing; do not resolve it. |
| A motive the author left open gets an answer in the shape. | Leave it open, or ask the author. |
| An earlier try's dead turn up as a roll call. | One, when something in this episode calls them up. |

## Example

Made up; the names, species and ids belong to no run or fixture:

```markdown
---
status: agreed
---
## What changes in the teller
She stops pretending the gym can wait.

## Log beats it needs
- Bramble the Thornpup dies to a wild Gloomrat [run-c:e003120]. The draft may keep the battle offstage.
- The second badge [run-c:e003301].

## Invented scenes
- (invented) The night before the gym, she sorts the bag twice and leaves Bramble's ball where it was.

## Where it breathes, where it hurts
Breathes in the town between the two beats. Hurts at the bag, not at the death. Pivotal: the bag scene.

## What stays unsaid
Whether she blames the Gloomrat or herself.

## Setups
Pays off the habit of counting balls (invented.md). Plants the empty slot she keeps in the party.
```
