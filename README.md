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

## Damage calculator setup

The local damage calc (`pipeline/calc`, Node + `@smogon/calc`) needs `npm ci --prefix pipeline/calc`
once. `start.sh` runs it automatically if `pipeline/calc/node_modules` is missing (and npm is on
PATH); tests skip the calc suite if `node` or `node_modules` is absent.

## Adding a ROM

```
uv run nuz onboard <path/to/rom.gba> [--layout vanilla|expansion]   # creates roms/<rom-id>/
./start.sh <rom-id>                                                # load a save in the overworld
uv run nuz discover <rom-id>                                       # guided, ~5 min, answers prompts
uv run nuz new-run <rom-id> <run-id>                               # runs/<run-id>/ with default rules.yaml
```

`onboard` copies the ROM, writes a `profile.json` skeleton (fingerprint for ROM checks) and a
`hack_features.yaml` survey to fill in. `discover` finds the RAM addresses the hack moved
(party, SaveBlock pointers, `gMain`, enemy party) by walking, warping through a door and
starting a wild battle, and writes `profile.json` plus `profile_report.md` with the evidence
for each address. Run rules live in `runs/<run-id>/rules.yaml` and are per run.

## MCP server

`.mcp.json` registers the `nuz` server (`python -m pipeline.mcp_server`, `NUZ_ROM_ID` selects
the ROM profile). Tools: `get_state(detail=False)` (mode, map, position, party, enemy) and
`press_buttons(seq)` (raw keys, returns the new state). It refuses to run if the loaded ROM's
fingerprint doesn't match the profile.

Goal tools (each returns `{status, reason, ...}`):
- `walk_to(x, y, avoid_grass=True)` walks to a tile, re-planning; warp tiles and off-map edge tiles change maps.
- `interact(direction=None)` faces a direction, presses A and advances the dialogue.
- `advance_dialog()` presses through open dialogue until it closes or a prompt opens.
- `choose(option)` picks a 0-based option in the open prompt menu.

`get_state(detail=True)` adds `objects`, `text` and, in overworld/dialogue, map `exits`.

## Tests

`uv run pytest` runs the offline suite. `uv run pytest -m live` needs mGBA running with the
bridge (`./start.sh <rom-id>`; reader tests also need `NUZ_ROM_ID`).
