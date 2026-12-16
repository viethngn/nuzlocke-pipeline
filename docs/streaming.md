# Streaming a run

One stream per gym badge. The agent plays in mGBA, `nuz ui` draws the overlay, OBS puts both on Twitch.

## OBS scene
1. Add a **macOS Screen Capture** source with method **Window**, and pick the mGBA game window (title starts "mGBA - "), not the app or the display: app capture shows every mGBA window, including the Scripting console. Set the scale filter to **Point** (keeps pixels sharp).
   - Scale it into the 1440×960 game area: Edit Transform, bounding box 1440×960, position 0,0, scale to inner bounds. Crop the window title bar (56 px on a Retina screen, 28 on others); that leaves exactly 3:2.
   - Keep the mGBA window uncovered while live (on its own screen or desktop, or at least on top). macOS lets mGBA stop redrawing a fully covered window, and OBS then shows a frozen frame while the game runs on.
   - After each mGBA restart, pick the window again in the source's properties (the window id changes).
2. Add a **Browser** source on top: URL `http://localhost:8765/overlay`, width 1920, height 1080.
3. Add an **Application Audio Capture** source for mGBA (game sound).

## Twitch output
Settings → Output → Advanced: encoder **Apple VT H.264**, rate control **CBR**, bitrate about **6000 kbps**, keyframe interval **2 s**. Video: 1920×1080 at 60 fps. Set both the canvas and the output resolution to 1920×1080 (Settings → Video).

## Start order
First time only: `npm --prefix ui ci && npm --prefix ui run build`

1. `./start.sh <rom> <run>` (the game).
2. `uv run nuz ui <rom> <run>` (the overlay).
3. OBS: check the scene, then Start Streaming.

## The end of a stream
When a gym badge is won, or the run ends (won or lost), the agent says a goodbye (this episode, who carried it, who fell, what is next) and stops. The overlay then shows an end card with the episode result, the team and the fallen, and "See you next stream".

Next stream: run `uv run nuz ui <rom> <run>` again and start OBS.

### Auto stop (optional)
Lets the pipeline stop the stream for you, 45 seconds after the end card shows.
1. In OBS: Tools → WebSocket Server Settings, enable the server, set a password.
2. In the terminal, before `nuz ui`: `export OBS_WS_PASSWORD=<that password>`
3. Start the overlay with `uv run nuz ui <rom> <run> --auto-stop`.

If OBS cannot be reached, it says why and does nothing else. Without `--auto-stop`, wait for the end card and the goodbye, leave it up about 30 seconds, then press Stop Streaming.

## Test without going live
Press **Start Recording** instead of Start Streaming. The overlay works the same. `--auto-stop` only stops a stream, not a recording.

## Rehearse
`uv run nuz ui <rom> <run> --replay` plays a finished run back through the overlay (each end card shows 10 seconds), with no game running. Use it to check the scene before going live.

## YouTube later
Keep the same scene. Send to Twitch and YouTube at once with a multistream plugin for OBS (such as Aitum) or a service like Restream. Keep each YouTube broadcast under 12 hours.
