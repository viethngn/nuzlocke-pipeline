# nuzlocke-pipeline

## Decision log (required)
Every decision is appended to `docs/decision-log.md` as it is made, in the entry format at the top of that file (next free `D-NNN`). That covers:
- design choices
- rulings while executing a plan
- fixes that change an approach
- per-ROM findings that change behaviour
- user choices

Log it in the same commit as the change it explains. Never edit old entries: add a new entry that supersedes one. When onboarding a new ROM, read the `general` entries and the `rom:*` entries for ROMs on the same base first.

## Where things are
- Handover: read `docs/handover-live-play.md` first, for development and live play (method, guardrails, code map, open items).
- Spec: `docs/superpowers/specs/`. Plans: `docs/superpowers/plans/`.
- Per ROM: `roms/<rom-id>/`, containing `profile.json`, `profile_report.md`, `hack_features.yaml`, `docs/` (official docs) and `runs/`. ROMs, saves and states are git-ignored and never committed.
- Live play needs `./start.sh <rom-id> [run-id]` (mGBA 0.11 with `--script`). Live tests: `uv run pytest -m live`.
