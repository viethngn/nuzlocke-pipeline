# M0–M1: Setup, Bridge, Onboarding, State — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command (`./start.sh seaglass-3.0-b9f4d332`) launches mGBA 0.10.5 with our Lua bridge loaded. Python can then read a checked, compact `GameState` (party, position, map, mode) from live Seaglass 3.0, using addresses discovered and saved in a per-ROM profile with evidence.

**Architecture:** A game-agnostic Lua bridge inside mGBA serves newline-delimited JSON over TCP 127.0.0.1:8888. Long operations (key presses, frame waits, run-until-condition) answer only when they finish. Python owns all game knowledge:
- ROM identity by SHA1
- per-ROM folders and profile
- Gen 3 text and Pokémon decoders, with vanilla and expansion layouts
- RAM discovery by diffing memory and scanning for valid checksums
- a state reader exposed as a minimal MCP server

**Tech Stack:** Python 3.12 via `uv`, `pytest`, `mcp` (the official Python SDK, using FastMCP), `pyyaml`. Lua 5.4 inside mGBA, with vendored `rxi/json.lua` (MIT). AppleScript through `osascript`. Node isn't needed until M3.

**Spec:** `docs/superpowers/specs/2026-11-14-nuzlocke-pipeline-design.md` (sections 3, 5.1, 5.2, 5.2a, 5.4, 5.11, 7) and `docs/superpowers/specs/2026-11-15-agent-decisions.md` (section 7).

## Global Constraints
- mGBA is **0.10.5** at `/Applications/mGBA.app` and has no `--script` flag. The bridge may use only 0.10.5 scripting APIs (reference: https://mgba.io/docs/scripting.html). If `$MGBA` points at a nightly build, `start.sh` uses `--script` instead.
- Bridge address: `127.0.0.1`, port **8888** (configurable through `NUZ_BRIDGE_PORT`).
- **ROMs are identified by SHA1, never by header.** Seaglass 3.0 = `b9f4d332d30fc88c379f9e037f9eae3b2755ead4`; vanilla US Emerald reference = `f3ae088181bf583e55daf962a92bb46f4f1d07b7`. Both have the header `BPEE`.
- ROM folder ids: `roms/seaglass-3.0-b9f4d332/` and `roms/emerald-us-f3ae0881/`.
- Every discovered address in `profile.json` carries `evidence` (its source plus the checks it passed). No unchecked address is ever used by the state reader.
- ROMs, `*.sav`, save states and screenshots are never committed (`.gitignore` already covers them).
- Game state lives in files and code, never in the LLM.
- Tests: `uv run pytest` runs offline tests only. Tests that need a running mGBA are marked `@pytest.mark.live` and run with `uv run pytest -m live`.
- GBA key bits: A=0, B=1, Select=2, Start=3, Right=4, Left=5, Up=6, Down=7, R=8, L=9.

## Review Focus
1. **Paused emulator or bridge not loaded:** frame callbacks don't run while mGBA is paused, so requests hang. The client must time out with the message `bridge did not answer within Ns (is mGBA paused or the bridge not loaded?)`. Test in Task 3.
2. **Stale mGBA holding port 8888:** `start.sh` must detect an existing listener and quit with `port 8888 in use: another mGBA/bridge is running (run ./stop.sh)` instead of launching a second copy. Test in Task 4.
3. **Empty, corrupted or "Bad Egg" party slots:** the party decoder returns `None` for empty slots and `{"bad_checksum": true}` for slots that fail the checksum, and never raises. Test in Task 6.
4. **New game before the starter (party count 0) and title screen:** `get_state` returns `mode="unknown"` or `"overworld"` with an empty party, without crashing. Test in Task 9.
5. **Profile doesn't match the loaded ROM** (a different SHA1, or the game code read from the bridge doesn't match): the state reader refuses with `loaded ROM does not match profile <rom-id>`. Test in Task 9.

---

### Task 1: Project scaffold, ROM registry, folder layout

**Files:**
- Create: `pyproject.toml`, `pipeline/__init__.py`, `pipeline/cli.py`, `pipeline/rom/__init__.py`, `pipeline/rom/identify.py`, `pipeline/paths.py`
- Create: `tests/test_identify.py`, `tests/conftest.py`
- Move: `rom/Pokemon Seaglass V3.0.gba` → `roms/seaglass-3.0-b9f4d332/rom/`; `rom/1986 - Pokemon Emerald (U)(TrashMan).gba` → `roms/emerald-us-f3ae0881/rom/`

**Interfaces:**
- Produces:
  - `pipeline.paths.REPO: Path`, `pipeline.paths.rom_dir(rom_id: str) -> Path`
  - `pipeline.rom.identify.RomInfo` (dataclass: `sha1: str, size: int, title: str, game_code: str, base_guess: str`)
  - `identify(path: Path) -> RomInfo`
  - `known_rom_id(sha1: str) -> str | None`
  - CLI `uv run nuz identify <rom>`

- [ ] **Step 1:** `uv init --package --name nuzlocke-pipeline`, then adjust it so the package is `pipeline/`. Add the console script `nuz = "pipeline.cli:main"`, the dependencies `mcp`, `pyyaml`, the dev dependency `pytest`, and pytest marker `live`, with default `addopts = "-m 'not live'"`.
- [ ] **Step 2: Write failing tests** in `tests/test_identify.py`:
  - `test_identify_reads_header`: a 0x200-byte temp file with `b"POKEMON EMER"` at 0xA0 and `b"BPEE01"` at 0xAC → `title == "POKEMON EMER"`, `game_code == "BPEE"`, `base_guess == "E"`.
  - `test_known_rom_ids`: `known_rom_id("b9f4d332d30fc88c379f9e037f9eae3b2755ead4") == "seaglass-3.0-b9f4d332"` and `known_rom_id("f3ae088181bf583e55daf962a92bb46f4f1d07b7") == "emerald-us-f3ae0881"`.
  - `test_unknown_rom_id_is_none`.
- [ ] **Step 3:** Run `uv run pytest tests/test_identify.py -v`. Expected: FAIL (import error).
- [ ] **Step 4:** Implement `identify` (SHA1 of the whole file; `base_guess` from the game code: `AXVE`/`AXPE` → `"RS"`, `BPEE` → `"E"`, `BPRE`/`BPGE` → `"FRLG"`). Implement `known_rom_id` from a dict in `identify.py`. Implement the CLI with `argparse` subcommands.
- [ ] **Step 5:** Run the tests. Expected: PASS. `uv run nuz identify "roms/seaglass-3.0-b9f4d332/rom/Pokemon Seaglass V3.0.gba"` prints SHA1 `b9f4d332…` and code `BPEE`.
- [ ] **Step 6:** Move the ROMs with plain `mv` (they're git-ignored), remove the empty `rom/` folder, check that `git status` shows no `.gba`, then commit `feat: project scaffold and ROM identification`.

### Task 2: Lua bridge

**Files:**
- Create: `pipeline/bridge/bridge.lua`, `pipeline/bridge/json.lua` (vendored rxi/json.lua v0.1.2, licence header kept)
- Create: `tests/live/test_bridge_live.py`

**Interfaces:**
- Produces the wire protocol (this is the contract for Task 3):
  - **Request:** `{"id": int, "cmd": str, "args": {...}}`, or `{"id": int, "batch": [{"cmd":…, "args":…}, …]}`. One JSON object per line.
  - **Response:** `{"id": int, "ok": true, "result": …}`, or `{"id": int, "ok": false, "error": str}`. A batch's result is a list, one entry per sub-command. The batch stops at the first error and reports `{"ok": false, "error": …, "index": i}`.
  - **Commands:**

    | Command | Args | Result |
    |---|---|---|
    | `ping` | — | `{frame, title, code}` |
    | `read_ranges` | `ranges: [[addr, len], …]`, each len ≤ 0x10000 | `[hex_string, …]` |
    | `write_range` | `addr, hex` | `true` (debug only) |
    | `press` | `seq: [{keys: ["A", …], hold: int, release: int}, …]` | **Deferred.** Answers `{frame}` once the whole sequence has been held and released. |
    | `advance` | `frames` | **Deferred.** Answers `{frame}`. |
    | `run_until` | `watch: {addr, size: 1\|2\|4, op: "changed"\|"eq"\|"ne", value?}, max_frames` | **Deferred.** Checked every frame. Answers `{met: bool, frames: int, value: int}`. |
    | `screenshot` | `path` | `path` |
    | `save_state` | `path` | `true` |
    | `load_state` | `path` | `true` |

  - Only one deferred operation runs at a time. Later requests queue in order behind it.

- [ ] **Step 1:** Implement `bridge.lua`:
  - `socket.bind("127.0.0.1", port)` with `port = 8888`, then `listen`.
  - Accept and read through socket event callbacks (`"received"`), buffering by line.
  - On `callbacks:add("frame", …)`: advance any deferred operation, applying keys with `emu:setKeys(bits)`.
  - Print `nuz-bridge listening on 127.0.0.1:8888` on success, or `nuz-bridge bind failed: <err>`.
  - Guard against loading twice with a global `NUZ_BRIDGE_LOADED`: if it's already set, print `already loaded` and return.
- [ ] **Step 2: Write the live test** `tests/live/test_bridge_live.py` (raw socket, no client yet):
  - `test_ping`: the code is `"BPEE"`.
  - `test_read_ranges_bios_region`: reading `[[0x08000000, 16]]` gives 32 hex chars, and `[[0x080000A0, 12]]` decodes to `POKEMON EMER`.
  - `test_advance_is_deferred`: `advance 30` returns a frame ≥ the frame before + 30.
  - `test_batch_error_index`: a batch `[ping, {cmd:"nope"}]` → `ok:false, index:1`.
- [ ] **Step 3:** Start mGBA by hand with Seaglass, load the script through Tools → Scripting, run `uv run pytest -m live tests/live/test_bridge_live.py -v`. Expected: PASS.
- [ ] **Step 4:** Commit `feat: lua bridge with deferred ops and batching`.

### Task 3: Python emulator client

**Files:**
- Create: `pipeline/emu/__init__.py`, `pipeline/emu/client.py`
- Create: `tests/test_client.py` (with an in-process fake bridge built on `socketserver`), `tests/live/test_client_live.py`

**Interfaces:**
- Consumes: Task 2's protocol.
- Produces `pipeline.emu.client.EmuClient(host="127.0.0.1", port=8888, timeout=10.0)` with:
  - `ping() -> dict`
  - `read(addr: int, n: int) -> bytes`
  - `read_many(ranges: list[tuple[int, int]]) -> list[bytes]` (one round trip)
  - `press(seq: list[KeyPress]) -> int` (returns the frame)
  - `advance(frames: int) -> int`
  - `run_until(addr: int, size: int, op: str, value: int | None, max_frames: int) -> UntilResult`
  - `screenshot(path: Path) -> Path`
  - `save_state(path: Path)`, `load_state(path: Path)`
  - `batch(cmds: list[tuple[str, dict]]) -> list`
- Also produces the dataclasses `KeyPress(keys: tuple[str, ...], hold: int = 6, release: int = 6)` and `UntilResult(met: bool, frames: int, value: int)`, and the exceptions `BridgeTimeout`, `BridgeError`.

- [ ] **Step 1: Write failing tests** in `tests/test_client.py` against the fake bridge:
  - `test_read_decodes_hex`
  - `test_read_many_single_roundtrip` (the fake counts requests == 1)
  - `test_bridge_error_raises` (`BridgeError` message equals the error text)
  - `test_timeout_message`: the fake never replies, `timeout=0.2` → `BridgeTimeout` whose message contains `is mGBA paused or the bridge not loaded?`
  - `test_ids_match_responses`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement with a blocking socket and a line reader. Deferred commands use `timeout + frames/60 * 2` seconds.
- [ ] **Step 4:** Run the offline tests. Expected: PASS. Then run the live `test_client_live.py::test_press_returns_after_release`, which presses B (hold 2, release 2) and expects the returned frame to be ≥ the start + 4.
- [ ] **Step 5:** Commit `feat: emu client`.

### Task 4: start.sh / stop.sh (no manual bridge loading)

**Files:**
- Create: `start.sh`, `stop.sh`, `pipeline/launch/load_bridge.applescript`, `pipeline/launch/launch.py`
- Create: `tests/test_launch.py`

**Interfaces:**
- Consumes: `EmuClient.ping`, `pipeline.paths.rom_dir`.
- Produces:
  - `./start.sh <rom-id> [run-id] [--recover]` and `./stop.sh`
  - `pipeline.launch.launch.port_in_use(port: int) -> bool`
  - `start(rom_id: str, run_id: str | None, recover: bool) -> None`
  - `stop() -> None`

- [ ] **Step 1: Write failing tests:**
  - `test_port_in_use_detects_listener` (bind a temporary listener and assert `True`)
  - `test_start_refuses_when_port_busy`: `start()` raises `SystemExit` with the message `port 8888 in use: another mGBA/bridge is running (run ./stop.sh)`
  - `test_start_rejects_unknown_rom_dir`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement `launch.py`:**
  1. Find the single `.gba` in `roms/<id>/rom/`.
  2. If `$MGBA` is set, run `"$MGBA" --script pipeline/bridge/bridge.lua <rom>`. Otherwise run `open -a /Applications/mGBA.app --args <rom>`, then `osascript load_bridge.applescript <abs path to bridge.lua>`.
  3. Poll `ping` every 0.5 s for up to 20 s.
  4. Print `bridge up: <title> <code> frame=<n>`.

  `--recover` is parsed and passed through but only prints `recovery load not implemented until M5` in this milestone. `stop()` saves a state to `roms/<id>/runs/<run>/saves/stop-<timestamp>.ss0` if a run is active, then quits mGBA through `osascript -e 'quit app "mGBA"'`.
- [ ] **Step 4: Implement the AppleScript:**
  - Using System Events, activate mGBA and click menu bar item "Tools" → menu item "Scripting...".
  - In the Scripting window, use the "File" menu → "Load script...". If the name differs, list the menu items with `osascript -e 'tell application "System Events" to get name of menu items of menu 1 of menu bar item "Tools" of menu bar 1 of process "mGBA"'` and use the actual titles.
  - In the file dialog, press cmd-shift-G, type the path, press Return, then Return again.
  - Document the one-time macOS Accessibility permission in `README.md` (a short section).
- [ ] **Step 5:** Run the offline tests (PASS). Then run `./start.sh seaglass-3.0-b9f4d332` manually from a fresh state. Expected: `bridge up: POKEMON EMER BPEE frame=…` with no clicks. Run it again while it's running: expect the port-in-use message. `./stop.sh` should quit mGBA.
- [ ] **Step 6:** Commit `feat: start/stop scripts with automatic bridge load`.

### Task 5: Gen 3 text decoding

**Files:**
- Create: `pipeline/rom/charmap.py`, `tests/test_charmap.py`

**Interfaces:**
- Produces:
  - `decode_text(data: bytes, charset: str = "en") -> str` (stops at `0xFF`; `0xFE` → `"\n"`; `0xFA`/`0xFB` → `"\n"`; control codes `0xFC xx…` skipped with their argument lengths; unknown bytes → `"�"`)
  - `encode_text(s: str) -> bytes` (for tests and nicknames)

- [ ] **Step 1: Write failing tests:**
  - `test_decode_basic`: `bytes([0xC3,0xBB,0xC6,0xC6,0xC9,0xFF]) == "Hello"`
  - `test_digits_space`: `0x00` → `" "`, `0xA1..0xAA` → `"0".."9"`
  - `test_roundtrip_nickname("TORCHIC")`
  - `test_stops_at_terminator`
  - `test_control_code_skipped` (`FC 01 02` is skipped)
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the table for the English Gen 3 charset: `0xBB–0xD4` = A–Z, `0xD5–0xEE` = a–z, `0xA1–0xAA` = 0–9, plus punctuation from pokeemerald `charmap.txt`. Control-code argument lengths also come from pokeemerald `charmap.txt` / `gTextCtrlArgLengths`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: gen3 text codec`.

### Task 6: Pokémon struct decoder (vanilla and expansion layouts)

**Files:**
- Create: `pipeline/state/__init__.py`, `pipeline/state/pokemon.py`, `tests/test_pokemon.py`, `tests/helpers/mon_builder.py`

**Interfaces:**
- Consumes: `decode_text`.
- Produces:
  - `decode_party_mon(raw: bytes, layout: str) -> Mon | None | dict`, where `layout` is `"vanilla"` or `"expansion"`. Returns `None` for an empty slot (personality == 0 and species == 0) and `{"bad_checksum": True}` when the checksum fails.
  - The dataclass `Mon(personality: int, ot_id: int, nickname: str, species: int, held_item: int, exp: int, moves: list[int], pp: list[int], evs: dict, ivs: dict, ability_slot: int, is_egg: bool, level: int, hp: int, max_hp: int, stats: dict, status: int, shiny: bool, nature: int)`
  - Test helper: `build_party_mon(**fields, layout) -> bytes`, the encoder used only by tests.

- [ ] **Step 1: Write failing tests** using `build_party_mon`:
  - `test_decode_vanilla_roundtrip`: species 280, level 5, moves `[33, 45, 0, 0]`, nickname `"RALTS"` all match.
  - `test_substructure_order_all_24`: for personality values covering `p % 24` from 0 to 23, the decode is correct.
  - `test_checksum_failure_flag`: flip one encrypted byte → `{"bad_checksum": True}`.
  - `test_empty_slot_none`
  - `test_expansion_species_above_411`: species 1000 with the expansion layout decodes to 1000.
  - `test_nature_is_personality_mod_25`
  - `test_shiny_formula`: `(tid ^ sid ^ (p >> 16) ^ (p & 0xFFFF)) < 8`. Seaglass may use a different threshold; it's taken from the profile later. The default is 8.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement.** The party Pokémon struct is 100 bytes:
  - personality @0, otId @4, nickname @8 (10 bytes), checksum u16 @28
  - 48 encrypted bytes @32, XOR'd as u32 words with `personality ^ otId`
  - substructure order = `["GAEM","GAME","GEAM","GEMA","GMAE","GMEA","AGEM","AGME","AEGM","AEMG","AMGE","AMEG","EGAM","EGMA","EAGM","EAMG","EMGA","EMAG","MGAE","MGEA","MAGE","MAEG","MEGA","MEAG"][personality % 24]`
  - checksum = the u16 sum of the 48 decrypted bytes
  - status u32 @80, level @84, hp @86, maxHP @88, then attack, defence, speed, sp. attack, sp. defence

  The expansion layout differs in bitfields inside the substructures (species is the low 11 bits of the u16 at G+0; held item is the low 10 bits of G+2; experience is the low 21 bits of G+4; PP bonuses and friendship sit beside them). Pin the exact field widths from the pokeemerald-expansion `include/pokemon.h` `struct PokemonSubstruct0..3` for the release closest to Seaglass 3.0 (October 2024, around expansion 1.9). Record the version used in a module constant `EXPANSION_LAYOUT_SOURCE`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: party mon decoder (vanilla + expansion)`.

### Task 7: Reference profile (vanilla Emerald) and profile schema

**Files:**
- Create: `pipeline/rom/profile.py`, `pipeline/rom/profiles/BPEE_vanilla.json`, `tools/build_vanilla_profile.py`, `tests/test_profile.py`

**Interfaces:**
- Produces:
  - `Profile` (dataclass: `rom_id, sha1, base, layout, symbols: dict[str, Symbol], mode_signatures: dict[str, int], fingerprint: dict, hack_features: dict, verified: bool`)
  - `make_fingerprint(rom_path: Path, offset: int = 0x100000) -> dict`, which returns `{offset, hex}` for 64 bytes. It's used by `nuz discover` (Task 8) and `onboard` (Task 10).
  - `Symbol(addr: int, size: int, evidence: list[str])`
  - `load_profile(rom_id: str) -> Profile`
  - `save_profile(p: Profile) -> None`, which writes `roms/<id>/profile.json`
  - `require(p: Profile, name: str) -> Symbol`, which raises `ProfileError("symbol <name> not verified")` if the symbol is missing or has empty `evidence`
- Required symbol names, used by Tasks 8 and 9: `gPlayerParty`, `gPlayerPartyCount`, `gEnemyParty`, `gSaveBlock1Ptr`, `gSaveBlock2Ptr`, `gMain`, `gBattleTypeFlags`, `gObjectEvents`, `gMapHeader`, `gBackupMapLayout`, `sb1.pos` (offset in SaveBlock1), `sb1.location` (offset), `sb2.playerName` (offset), `sb2.playerTrainerId` (offset).

- [ ] **Step 1:** `tools/build_vanilla_profile.py` downloads `https://raw.githubusercontent.com/pret/pokeemerald/symbols/pokeemerald.sym` into the scratchpad (not the repo), extracts the symbols above, and writes `BPEE_vanilla.json` with `evidence: ["pret/pokeemerald symbols branch"]`. Take the SaveBlock offsets from pokeemerald `include/global.h`: `pos` @0x0, `location` @0x4, `playerName` @0x0, `playerTrainerId` @0xA. Run it and commit the JSON.
- [ ] **Step 2: Write failing tests:**
  - `test_require_rejects_unverified` (empty evidence → `ProfileError`)
  - `test_roundtrip_save_load(tmp_path)`
  - `test_vanilla_profile_has_required_symbols`
- [ ] **Step 3:** Run, implement, run again. Expected: PASS.
- [ ] **Step 4: Live check on the vanilla fixture.** Write `tests/live/test_vanilla_profile_live.py::test_party_checksums_valid` (needs an Emerald save with a starter; skip with a reason if the party count is 0): read `gPlayerParty` and decode with `layout="vanilla"`, and the first slot is not bad-checksum. Run it after `./start.sh emerald-us-f3ae0881`.
- [ ] **Step 5:** Commit `feat: profile schema and vanilla Emerald reference profile`.

### Task 8: RAM discovery toolkit and the Seaglass profile

**Files:**
- Create: `pipeline/rom/discover.py`, `tests/test_discover.py`
- Create (generated): `roms/seaglass-3.0-b9f4d332/profile.json`, `roms/seaglass-3.0-b9f4d332/profile_report.md`

**Interfaces:**
- Consumes: `EmuClient`, `decode_party_mon`, `Profile`.
- Produces:
  - `snapshot(c: EmuClient, regions=EWRAM_IWRAM) -> dict[int, bytes]` (EWRAM `0x02000000–0x0203FFFF`, IWRAM `0x03000000–0x03007FFF`)
  - `diff_candidates(before, after, size: int, delta: int) -> set[int]`, the addresses whose signed value changed by exactly `delta`
  - `find_party(snap, layout) -> list[int]`, the addresses where at least `count` consecutive 100-byte structs pass the checksum and the byte at `addr - 3` equals `count`
  - `find_pointers_to(snap, target_range) -> list[int]`
  - CLI `uv run nuz discover <rom-id>`, which runs the guided procedure below and writes the profile and report

- [ ] **Step 1: Write failing offline tests** on synthetic snapshots:
  - `test_diff_candidates_step_right` (a u16 going 10→11 is found and unrelated changes are excluded)
  - `test_find_party_with_count_byte` (two built mons at a known address plus a count byte)
  - `test_find_party_ignores_lone_valid_struct`
  - `test_find_pointers_to`
- [ ] **Step 2:** Run, implement, run again. Expected: PASS.
- [ ] **Step 3: Implement the guided `nuz discover`.** It drives the game through the bridge using `press`; the user only needs a Seaglass save in the overworld with at least one Pokémon. Each step records evidence:
  1. **Player position:** snapshot, step Right (press `Right`, hold 16), snapshot, step Left. The intersection of the "+1" and then "−1" u16 candidates gives `x`. Do the same with Up and Down for `y`.
  2. **SaveBlock1 pointer and offsets:** the pointer in IWRAM that points into EWRAM at `x_addr - sb1.pos` (vanilla offset 0, checked against the `y` address = x + 2). Candidates come from `find_pointers_to`. Record the location offset by checking that the map group and number bytes change on a warp, which the user triggers by walking through a door when prompted.
  3. **Party:** `find_party(layout="expansion")`. Confirm the count matches the party screen; the user is asked to confirm the species of slot 1.
  4. **gMain and battle flags:** the user starts a wild battle when prompted. Compare overworld and battle snapshots for IWRAM u32 values pointing into ROM (`0x08xxxxxx`) that change, which are the callback candidates. Choose `gMain` as the candidate whose struct layout matches vanilla `gMain` (callback1 @0, callback2 @4), with the vanilla address (`0x030022C0`) as a prior. `gBattleTypeFlags` = the EWRAM u32 that is 0 in the overworld and non-zero throughout the wild battle, checked again in a second battle. Record the overworld and battle `callback2` values as `mode_signatures`.
  5. **gEnemyParty:** run `find_party` during the battle, excluding `gPlayerParty`.
  6. **Not discovered here** (deferred to M2, marked `pending` in the report): `gObjectEvents`, `gMapHeader`, `gBackupMapLayout`.

  Also write `profile.fingerprint` with `make_fingerprint`. Write `profile_report.md` listing each symbol, its address, its vanilla address, the difference and the evidence.
- [ ] **Step 4:** Run `./start.sh seaglass-3.0-b9f4d332`, then `uv run nuz discover seaglass-3.0-b9f4d332`. Expected: the profile is written with `gPlayerParty`, `gPlayerPartyCount`, `gEnemyParty`, `gSaveBlock1Ptr`, `sb1.pos`, `sb1.location`, `gMain` and `gBattleTypeFlags`, each with non-empty evidence.
- [ ] **Step 5:** Commit `feat: RAM discovery toolkit and Seaglass profile` (the profile and report are committed).

### Task 9: State reader and minimal MCP server

**Files:**
- Create: `pipeline/state/reader.py`, `pipeline/mcp_server.py`, `tests/test_reader.py`, `tests/live/test_reader_live.py`

**Interfaces:**
- Consumes: `EmuClient.read_many`, `Profile`/`require`, `decode_party_mon`, `decode_text`.
- Produces:
  - `GameState` (dataclass: `frame: int, mode: Literal["overworld", "battle", "unknown"], map_group: int, map_num: int, x: int, y: int, party: list[Mon | dict | None], enemy_party: list | None, player_name: str`)
  - `GameState.summary() -> dict` (compact: party as `{nick, species, lv, hp: "cur/max", status}`)
  - `read_state(c: EmuClient, p: Profile) -> GameState`: at most 2 bridge round trips, the first a `read_many` for all fixed addresses.
  - `check_rom(c: EmuClient, p: Profile) -> None` raises `ProfileError("loaded ROM does not match profile <rom-id>")`. The SHA1 can't be read through the bridge, so compare the 0xA0–0xBF header bytes plus a 64-byte fingerprint at a profile-chosen ROM offset (stored as `profile.fingerprint = {offset, hex}`, taken from the ROM file at onboarding).
  - MCP tools: `get_state(detail: bool = False) -> dict` and `press_buttons(seq: list[dict]) -> dict` (the raw escape hatch, which also returns `summary()` afterwards). The server reads `NUZ_ROM_ID` from the environment.

- [ ] **Step 1: Write failing offline tests** with a fake client returning canned bytes:
  - `test_empty_party_overworld` (count 0 → `party == []`, `mode` from callback2 = overworld signature)
  - `test_unknown_mode_for_unseen_callback`
  - `test_bad_checksum_slot_passthrough`
  - `test_rom_mismatch_refused` (fingerprint differs → the exact message above)
  - `test_summary_compact_shape` (keys exactly `nick, species, lv, hp, status`)
  - `test_read_state_two_roundtrips_max`
- [ ] **Step 2:** Run, implement, run again. Expected: PASS.
- [ ] **Step 3: Live test** `test_reader_live.py::test_walk_updates_position`: `read_state`, then `press` Right (hold 16), then `read_state` again. `x` changes by 1 (or stays the same if blocked; in that case try Left) and `mode == "overworld"`.
- [ ] **Step 4:** Register the server with Claude Code: `claude mcp add nuz --scope project -- uv run --directory <repo> python -m pipeline.mcp_server` with `NUZ_ROM_ID=seaglass-3.0-b9f4d332`. Check that `get_state` returns the party summary in a fresh session.
- [ ] **Step 5:** Commit `feat: state reader and minimal MCP server`.

### Task 10: ROM onboarding command and feature survey

**Files:**
- Create: `pipeline/rom/onboard.py`, `pipeline/rom/templates/hack_features.yaml`, `pipeline/rom/templates/rules.yaml`, `tests/test_onboard.py`
- Create (generated): `roms/seaglass-3.0-b9f4d332/hack_features.yaml`, plus a wiki scaffold through the `llm-wiki:create-wiki` skill in `roms/seaglass-3.0-b9f4d332/wiki/`

**Interfaces:**
- Consumes: `identify`, `known_rom_id`, `Profile`.
- Produces:
  - `onboard(rom_path: Path) -> str` (returns the rom-id): creates `roms/<id>/{rom,extracted,runs}/`, copies the ROM, writes the profile skeleton plus fingerprint, and copies `hack_features.yaml` from the template if it's missing.
  - `new_run(rom_id: str, run_id: str) -> Path`: copies `templates/rules.yaml` into `runs/<run>/rules.yaml` and creates `run.md`, `events.jsonl`, `shots/`, `saves/`.
  - CLI `nuz onboard <rom>` and `nuz new-run <rom-id> <run-id>`.
  - **`templates/rules.yaml`** is exactly the YAML block in spec section 5.7.
  - **`templates/hack_features.yaml`** keys, each value as `{value, source, confirmed: false}`: `mechanics_gen`, `phys_spec_split`, `fairy`, `level_caps` (`present`, `kind: soft|hard`, `scope`, `toggle`, `where`), `exp_share`, `tms_reusable`, `hm_system`, `difficulty_modes`, `battle_style_option`, `builtin_nuzlocke`, `randomizer`, `cheats_and_codes`, `extra_info_screens`, `minigames`, `docs` (list of URLs).

- [ ] **Step 1: Write failing tests:**
  - `test_onboard_creates_layout(tmp_path)` (redirect `REPO`)
  - `test_onboard_idempotent_keeps_existing_features`
  - `test_new_run_rules_match_spec_defaults`: the loaded YAML has `whiteout == "run_ends"`, `battle.style == "set"`, `encounters.separate_fishing_surf is False`, `encounters.repel_manipulation == "allowed"`, `hidden_info == "wiki_fair"`, `level_cap.over_cap == "bench"`, `cheats_and_codes == "forbidden"`
  - `test_fingerprint_written`
- [ ] **Step 2:** Run, implement, run again. Expected: PASS.
- [ ] **Step 3: Seaglass survey** (Claude does this as a step, not code). Run `nuz onboard` on the Seaglass ROM. Fill in `hack_features.yaml` from the sources listed in agent-decisions section 7, plus the official site (pokemonemeraldseaglass.com) and the release post, with each value's `source`. Scaffold the wiki with the `llm-wiki:create-wiki` skill and ingest the fetched docs with `llm-wiki:ingest`.
  - **In-game checks:** open the book on the player's desk, screenshot it once, and record the options (cap toggle, difficulty, battle style). Then set the battle style to Set.
  - **Ask the user to confirm the survey.** Set `confirmed: true` for each confirmed key.
- [ ] **Step 4:** `uv run nuz new-run seaglass-3.0-b9f4d332 run-001` creates the run folder with spec-default rules.
- [ ] **Step 5:** Commit `feat: rom onboarding, feature survey, run scaffold` (includes `hack_features.yaml` and the wiki, not the ROM).

---

## M1 exit check
1. Run `./stop.sh`, then `./start.sh seaglass-3.0-b9f4d332 run-001`. The bridge comes up with no clicks.
2. In a fresh Claude Code session, the `get_state` MCP tool returns the correct party (nicknames, levels, HP, matching the in-game screen) and position. Walking with `press_buttons` updates `x`/`y`.
3. `uv run pytest` passes with no failures; `uv run pytest -m live` passes with mGBA running.

The next plans (M2 movement, M3 battle and calc, M4 extraction and wiki, M5 Nuzlocke and log, M6 CFRU) will be written when M1 lands, using the profile and interfaces from this plan.
