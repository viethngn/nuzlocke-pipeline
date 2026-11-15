# nuzlocke-pipeline

## Starting a session

```
./start.sh <rom-id> [run-id] [--recover]
./stop.sh
```

`start.sh` launches mGBA with the ROM from `roms/<rom-id>/rom/`, loads the Lua bridge
automatically (mGBA 0.10.5 has no `--script` flag, so this uses AppleScript UI automation),
and waits until the bridge answers: `bridge up: <title> <code> frame=<n>`.
It refuses to start if the bridge port (`$NUZ_BRIDGE_PORT`, default 8888) is already in use.

**One-time macOS permission:** System Settings -> Privacy & Security -> Accessibility; enable
the app that runs the script (your terminal, or the Claude app). Without it the menu
clicks fail.

**Nightly build with `--script`:** set `MGBA=/path/to/mGBA` (binary) and `start.sh` runs
`"$MGBA" --script bridge.lua <rom>` detached, with no UI automation.

`stop.sh` saves a state to `roms/<rom-id>/runs/<run-id>/saves/` (if a run is active and the
bridge answers), then quits mGBA.
