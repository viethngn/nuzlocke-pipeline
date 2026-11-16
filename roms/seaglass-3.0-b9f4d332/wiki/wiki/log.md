# Seaglass 3.0 wiki — Log

**Summary**: Append-only record of every ingest and lint operation on this
wiki. Newest entry at the top.

**Sources**: (this file is an operational log — not backed by a specific source)

**Last updated**: 2026-11-17

---

## 2026-11-17 (ingest)

- Ingested `roms/seaglass-3.0-b9f4d332/docs/PatchNotes_EmeraldSeaglass3.0.txt` as `raw/patchnotes_emeraldseaglass3-0.md` and `Pokemon Emerald Seaglass Documentation v3.0.pdf` as `raw/pokemon-emerald-seaglass-documentation-v3-0.md`. The PDF's cover image was skipped (no vision endpoint).
- Created [[patch-notes-3-0]], [[seaglass-documentation-v3-0]], [[hack-features-overview]], [[exp-share-and-level-caps]], [[hm-system-revamp]], [[scuba-safari]], [[pinball-minigame]], [[wishing-well-and-wishing-stars]], [[dexnav]], [[cheat-codes]], [[hard-mode-and-options]], [[legendary-quests]], [[shiny-charm-quest]], [[easter-egg-pokemon]], [[known-issues]].
- The docs' encounter table, item lists and credits were not copied; they point to `extracted/`.
- Cross-checked claims against `extracted/script_events.json` and `encounters.json`; four differences in [[conflicts]].

## Wiki created

- Bootstrapped by the `create-wiki` skill.
- Awaiting first ingest.
