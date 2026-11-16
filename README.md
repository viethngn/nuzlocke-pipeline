# nuzlocke-pipeline

## Starting a session

```
./start.sh <rom-id> [run-id] [--recover]
./stop.sh
```

`start.sh` launches mGBA (`$MGBA`, default `/Applications/mGBA.app/Contents/MacOS/mGBA`)
with the ROM from `roms/<rom-id>/rom/` and `--script bridge.lua`, then waits until the bridge
answers: `bridge up: <title> <code> frame=<n>`. It refuses to start if the bridge port
(`$NUZ_BRIDGE_PORT`, default 8888) is already in use.

**mGBA version:** `--script` needs mGBA 0.11 (a development build from mgba.io). With 0.10.x,
`start.sh` opens the ROM and prints the steps to load `bridge.lua` by hand
(Tools > Scripting... > File > Load script...), then waits up to 5 minutes.

`stop.sh` saves a state to `roms/<rom-id>/runs/<run-id>/saves/` (if a run is active and the
bridge answers), then closes mGBA.
