# M6 slice 1: any vanilla base ROM onboards fully (design)

Status: draft for approval, 2026-12-06. Decisions: D-359, D-360.

## Intent and why
The pipeline was meant to be generic, but extraction and discovery only work on the pokeemerald-expansion layout
(D-074 deferred the rest to M6). The user wants any vanilla base ROM (Emerald, FireRed, Ruby, Sapphire, LeafGreen)
to go from a clean ROM to ready to play with no manual steps: profile, extracted tables, and the play tools.
This slice builds the generic path and proves it on vanilla Emerald first. FireRed and Ruby/Sapphire follow as their
own slices (D-360 order); this slice must make them mostly data work.

## Goals
- `nuz identify` / onboard / `nuz extract` / `nuz tables` / `nuz discover` run end to end on vanilla Emerald
  (`roms/emerald-us-f3ae0881`) and leave the same kinds of files Seaglass has (`profile.json`, `extracted/*.json`,
  `profile_report.md`), ready for `./start.sh`.
- A live check on vanilla Emerald: walk, fight the first rival battle, catch, use the bag, heal, save.
- A new vanilla ROM of a known base needs only data (a layout description), not new reader code.

## Non-goals
- Not FireRed, Ruby, Sapphire or LeafGreen yet (later slices), and not CFRU or newer expansion.
- No change to the expansion path's behaviour; Seaglass output must stay byte-identical (its tests are the guard).
- No vanilla-specific play logic in the tools (tools stay ROM independent, no play logic).
- Language stays English.

## Anti-goals
- A vanilla path that silently reads expansion offsets and returns plausible wrong data (every misread is a bug).
- Copying the extractors into a second set per base.

## Approaches (picked by the user: 1)
1. **Layout switch with a small struct description per base** (picked). Each reader takes its offsets and sizes from a
   description of the layout (species info, move, item, trainer, party mon, type chart, evolution, learnset, wild
   header, ...). Vanilla offsets come from pret source. Tables are located by pret's published symbols when the ROM's
   SHA-1 is known; **where anything differs, or the ROM is unknown, discovery decides** (the existing anchor-based
   search, adapted), and the result is checked on decoded known values.
2. Separate vanilla readers beside the expansion ones: simple, but duplicates logic per base. Rejected.
3. Pure discovery with no symbols: slow and needless, pret publishes exact symbols. Rejected as the main path, kept as
   the fallback.

## Constraints
- Every vanilla fact is verified against pret source (pokeemerald, the `symbols` branch for addresses) before it is
  used; the scouting notes in this repo's history are from memory and unverified.
- ROMs and symbols dumps that embed game data stay git-ignored; layout descriptions and code are tracked.
- Anything unread is reported, never guessed (D-074).
- Decision log (`docs/decision-log.md`) and `docs/handover.md` are updated in the same commit as each change.

## Scope found (scouting, to be verified)
- Extract (large): species, moves (no category: split by type), abilities and names in separate tables, items (44-byte
  struct), trainers (40 bytes, party variants by flags), learnsets and evolutions (different tables), type chart
  (byte triplets, Normal=0), wild encounter headers (4 fields), trades, script scan (vanilla opcode data), battle text
  and hold-effect / evolution-method data files. Map headers and events are probably the same.
- Onboarding: `discover/runner.py` defaults layout to expansion; `rom/engine.py` fixes the engine to expansion 1.9.3 so
  every vanilla profile reads as a mismatch; discovery steps need vanilla tables from `nuz tables`; the vanilla profile
  has 14 symbols and no rom_tables, layouts or signatures.
- Play tools (small): status2 bit layout, move flags/targets, the catch formula inputs, and the calc's type chart
  (`exec/executor.py`, `battle/state.py`, `battle/mechanics.py`, `preview_doubles.py`). `state/pokemon.py` already
  branches on vanilla.

## Parts the user decided
- Approach 1; differences are settled by discovery, not guessed.
- Vanilla Emerald first, others later (D-360).

## Answers to the builder check (user said "go" to all three, D-361)
- **"No manual step":** on a known SHA-1, RAM symbols and the mode and battle signatures come from pret's symbols;
  the live discover steps that remain are run by Claude through the existing checks (they confirm pret's symbols on the
  real ROM), using minimal test cheats on test runs only. Hand-editing profile files is never needed. The story-order
  `confirmed: false` flags still need the user, as for Seaglass (my call: that stays).
- **Fallback:** built and proven in this slice. A test hides the symbols for some tables and checks that discovery finds
  the same tables on vanilla Emerald. The full live RAM discovery for an unknown ROM already exists.
- **Ready to play:** a real run can start: all play tools work on vanilla Emerald, including nicknaming, learning
  moves, PC, Fly, bosses and level caps. The live check drives the real nuz MCP tools, with minimal test cheats to reach
  the rival battle (never on real runs). "Passes its own discover checks" means the existing per-step checks in
  `pipeline/rom/discover/` (my call).

## Left to the builder
- The exact shape of the layout description (data file vs code), as long as the readers stay shared.
- Task slicing, order of tables, and test fixtures (the Emerald ROM is available locally; tests must not commit it).
- How to fetch pret source (clone into a git-ignored scratch dir).

## Done when
1. Vanilla Emerald onboards with no manual step and passes its own discover checks.
2. Known-value anchors per table (e.g. Route 101 has Zigzagoon, Wurmple, Poochyena; Roxanne's Nosepass; Pokémon base
   stats of a few species match pret) pass.
3. The live check above passes on vanilla Emerald.
4. Seaglass extraction and the existing suite are unchanged (`uv run pytest -q -m "not live"`).
