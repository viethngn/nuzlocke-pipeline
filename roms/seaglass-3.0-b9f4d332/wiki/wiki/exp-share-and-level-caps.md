# EXP Share and Level Caps

**Summary**: How the party-wide EXP Share and the soft level cap work, per the docs.

**Sources**:
- `raw/pokemon-emerald-seaglass-documentation-v3-0.md`

**Last updated**: 2026-11-17

---

## EXP Share

The EXP Share is party-wide. Scott in Petalburg gives it right after Wally's catching tutorial (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 2). It is not active before that. The extracted data has an Exp. Share gift in Petalburg City, which agrees (`extracted/script_events.json`; see [[conflicts]] for checks).

## Soft level cap

The cap is soft, not a hard stop (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 2):

1. You gain EXP normally up to the highest level of the next gym leader's team.
2. Past that, EXP gain is halved for the next few levels.
3. Further on it is cut more.

The cap values per badge are in `extracted/bosses.json`. The extraction report says all badge caps equal the ROM's cap table (`extracted/extraction_report.md`).

The cap can be toggled in the desk book: see [[hard-mode-and-options]]. Run 001 plays with level caps on.

## Why it matters for a Nuzlocke

Grinding past the leader's top level is slow rather than blocked, so level-cap rules in `rules.yaml` should say whether the soft cap counts or a hard cap is enforced by the pipeline.


## Related pages

- [[hack-features-overview]]
- [[hard-mode-and-options]]
