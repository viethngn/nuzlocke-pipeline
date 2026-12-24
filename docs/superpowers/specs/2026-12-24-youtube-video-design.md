# YouTube videos from recordings (design)

Date: 2026-12-24. Milestone M7. Approved by the user 2026-12-24. Replaces the Twitch stream plan (D-582, D-584).

## Intent
No streaming. OBS records play; the recording becomes long YouTube videos and Shorts. The agent's reasoning and the
numbers behind it stay the thing worth watching, and must read on a phone.

## Goals
- **Long (1920×1080):** a redesigned live overlay, recorded into the picture. Nothing is cut here.
- **Shorts (1080×1920):** one command turns a moment of a recording into a HyperFrames project ready to edit.
- **Guide:** recording replaces streaming in the docs, the auto stop, the end card and the agent's goodbye.

## Non-goals
Picking moments, voice-over, editing long videos, uploading. All happen in the HyperFrames folder.

## Approaches
1. **One command builds the HyperFrames project (chosen by the user).** Every Short starts the same; the template lives here.
2. Export only a JSON of timed data. Less code, but each Short's layout is rebuilt by hand.
The long overlay had one sensible way: restyle the existing live page.

## Layout
`2026-12-24-youtube-layouts.md` holds regions, sizes, colours, overflow and motion.

### Changes to the layout reference
- **End card:** the two seats stay empty: no outlines, labels or "The run goes on". They would be recorded into the video.
- **End card size (from real goodbyes, 82-651 characters):** it spans y 72-1008. Over 230 characters the goodbye is 26/34 with as
  many lines as fit, cut at a sentence or word end. Sprites are 64 px when both the team and the fallen show.
- **KO labels:** the server sends "OHKO" when certain, "2HKO?" when not, nothing from 5HKO up. Real logs hold sentences.
- **Trainer battle before its first turn:** the panel says "Trainer battle".
- **Voice text:** the new text replaces the old at once and fades in; no cross-fade.
- **Short:** the game sits at y 104 (not 128), so 32 px separate it from the hook. Nothing else moves.
- **Sprites:** no 2× centre crop. It would cut the feet off most icons (art ends at row 27 on 415 of 502 Seaglass
  icons; 77 are larger than 16 px). Each icon is trimmed to its own art and drawn at the largest whole-number scale that
  fits its box, bottom-centred. No per-ROM setting.
- **Short team row:** the active member uses the battle card's HP (fresher than the log's party snapshot).
- **Short voice text:** revealed word by word at the same pace (60 characters a second), not by letter: each word is an
  element, so the frame is a pure function of time.

## Shorts command
`uv run nuz short <rom-id> <run-id> <recording> --start 12:34 --length 30 --name <project> [--hook "…"] [--out DIR] [--offset S]`
- **Project folder:** `<out>/<name>/`. Default `out`: `projects/` beside the folder that holds the recording
  (`video-maker/raw videos/x.mov` → `video-maker/projects/`). Never overwrites an existing project.
- **Footage:** cropped to the game area (1440×960 at 0,0), scaled to 960×640 by nearest neighbour, sound kept. The recording is only read.
- **Clock:** recording start = the file's `creation_time`; without it, OBS's file name (`YYYY-MM-DD HH-MM-SS`, local time).
  `--offset` seconds is added to the overlay's time to correct drift.
- **Data:** the log is replayed through the overlay's own reducers up to the clip, then one view per change inside it.
- **Refuses, writing nothing:** missing ffmpeg, a recording that is not 1920×1080, a clip outside the recording, a length
  over 180 s, a hook over 48 characters, a run with no events during the recording (wrong run), an unknown start time.

## Anti-goals
Unchanged: no spoilers (a trainer's unseen team, encounter tables), `stream_safe: false` never shows, the overlay never
presses a button or writes run files.

## Checks
The December test recording for clock alignment; an older run's log for battles, deaths and badges; `hyperframes check` on a built project.
