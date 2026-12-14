# Stories

Each story the story skills write lives in its own folder, `docs/stories/<story-id>/`. Story folders stay local:
they are git-ignored (the repo is public; D-581), as are run folders and each ROM's `stories.yaml`.

A story folder holds:
- `brief.md`: the author's brief. Start from `.claude/skills/story-beats/resources/brief-template.md`; a made-up
  filled example is beside it.
- `invented.md`: canon the author confirmed (personalities, running jokes, voice notes).
- `issues.md`: contradictions and stale facts the skills found, for the author to settle.
- `material/<span-name>.md`: what `story-beats` found in a span of the run.
- `shapes/<episode>.md`: the episode's shape, agreed with the author before drafting (`story-shape`).
- `episodes/<episode>.md`: the episodes, and nothing else (`story-draft`).
- `takes/<episode>.md`: alternate takes on an episode's pivotal pages, kept out of `episodes/` so no skill reads a
  take the author never picked as the episode.

`tests/test_story_skills.py` reads every `brief.md` and `invented.md` here and fails if a name from them shows up
inside `.claude/skills/`. The skills stay general; a story's names belong in its folder.
