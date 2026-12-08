# M6 slice: pokeemerald-expansion 1.15.2, proven on Heart & Soul v2.0.6 (design)

Status: draft for approval, 2026-12-07. Decisions: D-520 (the user's four choices), D-521 (builder calls).
Branch `claude/expansion-1-15-c0bcb1`, cut from `claude/auto-onboarding` (D-503: this branch uses D-520 and up).

## Intent and why
The user's next play is Pokémon Heart & Soul v2.0.6 (`roms/pokemon-hns-79ee6df0`). It is built on
pokeemerald-expansion 1.15.2 (D-502), and every engine constant in `pipeline/` is 1.9.3's (Seaglass) or pret
pokeemerald's (vanilla). A source inventory (`.superpowers/sdd/expansion-1-15/inventory.md`, git-ignored, every value
cited to source and checked on the ROM) shows the gap is about as large as the vanilla slice:
- Only 4 table finders work on H&S (species, moves, abilities, type chart). Items, species fields, trainers, class
  names, wild headers, battle prompts and std scripts fail; the battle string finder matches the wrong table.
- Struct layouts changed: items 44 bytes with a name pointer; moves 68 bytes with every flag moved and move targets
  now an enum; evolutions 12 bytes with a list of conditions and renumbered methods; trainers 52 bytes in a
  3-row difficulty table; wild headers 84 bytes with 4 time-of-day slots.
- Ids renumbered: battle script opcodes, battle string ids (and the table is indexed from 0), EFFECT_*,
  MOVE_EFFECT_*, HOLD_EFFECT_*, script commands (trainerbattle is a fixed 41 bytes, trainer id at +3).
- Battle RAM changed: BattlePokemon 136 bytes, status2 and status3 replaced by a 44-byte `Volatiles` block, weather
  bits renumbered, side-status bit 4 is Tailwind.
- H&S itself changes upstream 1.15.2 (the "fork" facts): 16 extra script commands 0xE7-0xF6, two battle string
  ids appended, SpeciesInfo 268 bytes (upstream 260, later pointers shifted), SaveBlock1 shifted by a 2-byte
  `saveVersion` (+4 with padding), badge flags from 0x880, 6 bag pockets (a config switch).

## Goals
- `nuz tables` and `nuz extract` run clean on H&S, with known-value anchors from its docs passing (starters, Route 29,
  Falkner, items, moves).
- The engine is read from the ROM (the RHH header's expansion version), and the engine check accepts 1.15.2.
- Every play-tool constant that differs comes from 1.15.2 (or H&S's patch) on H&S: move effects, battle script
  commands, string ids, script commands, status and volatile bits, weather, move targets and flags, bag pockets.
- Seaglass and vanilla Emerald stay unchanged: Seaglass extraction byte-identical, vanilla tests green,
  `uv run pytest -q` passes.

## Non-goals
- No live discover on H&S: the auto-onboarding session (D-501, D-503) runs it after this lands. This slice leaves
  H&S statically ready (profile skeleton, tables, extraction) plus the play constants.
- No onboarding automation; nothing in `pipeline/onboard_auto*` or the agent-driver files.
- No other expansion version (1.16.x, 1.10-1.14): only what 1.15.2 and H&S need. The mechanism must make the next
  version data work, not new readers, where its structs match.
- No H&S-only play logic in the tools (tools stay ROM independent).

## Anti-goals
- Reading H&S with 1.9.3 offsets and getting plausible wrong data (the battle-string false positive is the warning).
- H&S's fork facts in the shared 1.15.2 files: the next plain 1.15.2 hack would read shifted ids.
- A finder that only works because it knows a Johto name: hack names belong in per-ROM files.

## The user's choices (D-520)
1. **Base plus per-ROM patch.** `pipeline/rom/data/` holds plain upstream 1.15.2 files (layout, script commands,
   battle script commands, string ids, move effects, move effect ids, evolution methods, hold effects).
   `roms/<rom-id>/engine_patch.json` holds only what the hack changes (H&S: extra script commands, appended string
   ids, SpeciesInfo size and pointer offsets, bag pockets config, badge flag base). The loader merges base + patch.
2. **A kept generator script.** `scripts/gen_engine_data.py <expansion-source-dir>` writes the data files from an
   expansion source tree; run on upstream 1.15.2 it writes the base files, run on H&S it writes the patch as the
   difference from the base. Struct offsets come from compiling the tree's own headers with the Homebrew
   arm-none-eabi-gcc (D-360), the method the inventory used, so no offset is hand-copied.
3. **Two PRs.** PR 1 (static): engine detection and check, the data mechanism and files, tables and extract on H&S.
   PR 2 (play): the play-side constants and battle RAM. The auto-onboarding session can start its static steps on
   PR 1.
4. **Day and night encounters: all extracted, one area.** Each wild slot is extracted per time of day (morning, day,
   evening, night), tagged with its time. An area stays one Nuzlocke encounter whatever the time. An empty time slot
   falls back to the Day table (hns `src/wild_encounter.c:417-451`, `OW_TIME_OF_DAY_FALLBACK = TIME_DAY`); the
   extraction records that fallback rather than copying. Tools show what appears now and at other times (PR 2 reads
   the game clock).

## Builder calls (D-521; the user may overrule at plan review)
- **Engine from the ROM.** `identify`/`nuz tables` read the RHH ROM header (`src/rom_header_rhh.c`: expansion major,
  minor, patch) and record `mechanics.engine = "pokeemerald-expansion X.Y.Z"`. Seaglass reads 1.9.3 from its own
  header (a check of the reader). `profile.layout` stays `"expansion"`; the engine version picks the data files.
  An expansion version with no data files is refused by name ("no engine data for 1.12.0"), never mapped to the
  nearest.
- **One resolver.** `engine_data(name, profile)` replaces the module-level loads in `tables.py`, `battle_text.py`,
  `battle_script.py`, `script.py`, `mechanics.py`, `hits.py`, `hold_effects.py`, `evo_methods.py`: it picks the file
  by layout and engine version and applies the ROM's patch. Existing callers with no profile keep 1.9.3 (Seaglass),
  so nothing changes for it.
- **Finders.** Each finder anchors on engine-level facts every expansion ROM has (item 1 "POKé BALL", species and
  move names, struct shape checks, pointer validity), not on Hoenn or Johto names. Where a table has no such anchor
  (trainers, wild headers), the finder takes its anchor from `roms/<rom-id>/anchors.json` (e.g. H&S: trainer
  FALKNER, map "ROUTE 29"), written once per ROM like `flag_signature.json`; Seaglass keeps its current anchors as
  its defaults, so its output is unchanged.
- **Trainer difficulty.** Extract the Normal row (the default; `GetTrainerDifficultyLevel`). A trainer whose Easy or
  Hard row is filled gets those parties too, under `difficulty`. The implementer confirms the fallback for an empty
  row in hns `src/data.c` / `src/battle_main.c` and logs it.
- **Evolutions.** On 1.15.2 an evolution keeps `method`, `param`, `target` and adds `conditions` (the IF_* list, by
  name). Seaglass's JSON gains no key.
- **New JSON keys only where 1.15.2 needs them** (time of day, difficulty, conditions, item `pocket` 0-5 names), so
  Seaglass's files stay byte-identical.
- **Pointer tag.** Script command and special pointers may carry +ROM_SIZE (0x0A...); readers strip it on 1.15.2.

## Done when
**PR 1:** `nuz identify`/`onboard`/`nuz tables`/`nuz extract` run clean on H&S (every extraction check PASS or a
named not-applicable); anchors pass: the three Johto starters at Lv 5 (from the docs' starter scene), Route 29 day
land (Pidgey 50%, Sentret 25%, Hoppip 16%, Rattata 5%, Hoothoot 4%, Lv 2-3), Falkner (Pidgey Lv 8, Noctowl Lv 11 with
Sitrus Berry), Bulbasaur's base stats, Pound and Karate Chop, Master Ball, Leftovers' hold effect, TM01 Focus Punch;
the engine check accepts 1.15.2; Seaglass byte-identical; vanilla tests green; suite green; PR open.
**PR 2:** every ENGINE_FACTS module reads 1.15.2 constants on H&S (unit tests on synthetic RAM built from the
compiled struct offsets); Seaglass and vanilla behaviour unchanged; suite green; PR open naming what live discover
must still confirm (SaveBlock offsets, badge flags, bag, battle RAM) for the auto-onboarding session.

## Risks
- A source build is not byte-identical to the shipped ROM, so no symbols file: every table is found by finder and
  value-checked (the vanilla no-symbols path, D-372).
- Volatiles change what condition discovery can learn from RAM; PR 2 may find a tool needs a narrower reading on
  1.15.2. Any such gap is reported, never guessed.
- H&S's New Game options (Nuzlocke mode, difficulty, caps) change which trainer row and caps apply; the run records
  them (D-502).
