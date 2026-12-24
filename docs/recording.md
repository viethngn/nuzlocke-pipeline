# Recording a run for YouTube

OBS records mGBA with the overlay in the picture. That recording is the source of the long video and, through `nuz short`, of the Shorts. One recording per gym badge. Editing happens in the HyperFrames folder (`video-maker/` below), outside this repo.

## OBS scene
1. Add a **macOS Screen Capture** source with method **Window**, and pick the mGBA game window (title starts "mGBA - "), not the app or the display: app capture shows every mGBA window, including the Scripting console. Set the scale filter to **Point** (keeps pixels sharp).
   - Scale it into the 1440×960 game area: Edit Transform, bounding box 1440×960, position 0,0, scale to inner bounds. Crop the window title bar (56 px on a Retina screen, 28 on others); that leaves exactly 3:2. Shorts are cut from this rectangle, so keep it exact and put nothing over it.
   - Keep the mGBA window uncovered while recording (on its own screen or desktop, or at least on top). macOS lets mGBA stop redrawing a fully covered window, and OBS then records a frozen frame while the game runs on.
   - After each mGBA restart, pick the window again in the source's properties (the window id changes).
2. Add a **Browser** source on top: URL `http://localhost:8765/overlay`, width 1920, height 1080.
3. Add an **Application Audio Capture** source for mGBA (game sound).

## OBS output
- Settings → Video: canvas and output both 1920×1080, 60 fps.
- Settings → Output → Recording: path `video-maker/raw videos/`, format **.mov** (H.264, AAC). The file must keep its recording time: `nuz short` reads it, or OBS's own file name (`YYYY-MM-DD HH-MM-SS`), to line the run log up with the picture. Do not rename or re-encode a recording before cutting Shorts from it. Do not pause a recording either: every Short after the pause would show the overlay too late. Stop, and start a new one.

## Start order
First time, and after an overlay change: `npm --prefix ui ci && npm --prefix ui run build`

1. `./start.sh <rom> <run>` (the game).
2. `uv run nuz ui <rom> <run>` (the overlay).
3. OBS: check the scene, then **Start Recording**.

To see the overlay without a game: `uv run nuz ui <rom> <run> --replay` plays a finished run back (each end card shows 10 seconds). `http://localhost:8765/overlay?sample=battle` shows one state with made-up data (`battle`, `area`, `start`, `death`, `badge`, `end`; add `&result=won` or `lost` to `end`).

## The end of an episode
When a gym badge is won, or the run ends, the agent says a goodbye and stops. The overlay then shows the end card. Its right side is empty on purpose: YouTube's end-screen elements go there in Studio (a video at x 1088-1728, y 150-510; a round subscribe button at x 1258-1558, y 590-890). Leave the card up at least 20 seconds, then Stop Recording.

### Auto stop (optional)
Stops the recording for you, 45 seconds after the end card shows.
1. In OBS: Tools → WebSocket Server Settings, enable the server, set a password.
2. In the terminal, before `nuz ui`: `export OBS_WS_PASSWORD=<that password>`
3. Start the overlay with `uv run nuz ui <rom> <run> --auto-stop`.

If OBS cannot be reached, it says why and does nothing else.

## Make a Short
```
uv run nuz short <rom> <run> "video-maker/raw videos/<recording>.mov" --start 12:34 --length 30 --name my-short --hook "It had one HP left"
```
- `--start` is the time in the recording; `--length` is in seconds, up to 180.
- `--hook` is the headline, up to 48 characters. Without it the moment names itself.
- The project goes to `video-maker/projects/<name>/` (`--out` for another folder). An existing project is never overwritten.
- It holds the cropped clip with its sound, the overlay with the run's data at the right seconds, fonts and sprites. Edit it as any HyperFrames project, then check and render it with the two commands it prints.
- Start a battle clip after a move has been chosen: before a battle's first turn there are no numbers to show.
- **Timing:** on a 12-minute recording the overlay matched the picture within half a second. If a clip looks early or late, build it again under a new name with `--offset <seconds>` (positive: the overlay comes later).
- Team HP comes from the log, so benched members can lag behind the game until the next battle or party change; the one fighting is current.

## YouTube
- Long video: 1920×1080. End screens need a video of at least 25 seconds.
- Shorts: up to 3 minutes. The bottom quarter of the layout stays empty for the title and buttons.
